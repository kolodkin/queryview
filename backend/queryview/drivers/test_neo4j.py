"""Neo4j-specific behavior against a fake Bolt driver (no server): graph
values as JSON, labels as tables, paging, sorting, the read-only guard and
scripts. Registry conformance and config validation are in test_contract."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import neo4j
import pytest
from neo4j.exceptions import Neo4jError, ServiceUnavailable
from neo4j.graph import Graph, Node, Path
from neo4j.spatial import CartesianPoint
from neo4j.time import Date, DateTime, Duration

import queryview.drivers.neo4j as module
from queryview.drivers.base import (
    RUN_SQL_TIMEOUT_SECONDS,
    SCRIPT_ROW_CAP,
    SCRIPT_TIMEOUT_SECONDS,
    Column,
    DatabasesResult,
    Err,
    FieldsResult,
    RowsResult,
    TablesResult,
    TextResult,
    query_timeout,
)
from queryview.drivers.held import connections, owner
from queryview.drivers.neo4j import (
    Neo4jConfig,
    Neo4jDriver,
    browse_query,
    sorted_query,
    status_text,
    to_cell,
    to_rows,
    type_name,
)

CFG = Neo4jConfig("h", 7687, "u", "p")
DRIVER = Neo4jDriver()

g = Graph()
ada = Node(g, "4:x:0", 0, ["Person"], {"name": "Ada"})
ben = Node(g, "4:x:1", 1, ["Person"], {"name": "Ben"})
knows = g.relationship_type("KNOWS")(g, "5:x:7", 7, {"since": 2016})
knows._start_node, knows._end_node = ada, ben


def syntax_error(message):
    """A syntax error as the server sends it; str() of one is the driver's
    `{neo4j_code: …} {message: …} {gql_status: …}`, not the message."""
    return Neo4jError._hydrate_neo4j(code="Neo.ClientError.Statement.SyntaxError", message=message)


DATABASES = "SHOW DATABASES YIELD name, type WHERE type <> 'system' RETURN name ORDER BY name"


def fake_bolt(monkeypatch, replies):
    """A fake Bolt driver. Each run is logged as (query text, access mode,
    database, timeout) and answered from `replies`: query text → (keys, rows)
    or (keys, rows, counters), or an exception to raise. An unknown query
    raises KeyError. `fetched` is how many rows each fetch asked for."""
    log = SimpleNamespace(runs=[], auth=[], uri=[], closed=0, fetched=[])

    class _Result:
        def __init__(self, keys, rows, counters=None):
            self._keys, self._rows, self._counters = keys, list(rows), counters

        def keys(self):
            return self._keys

        async def fetch(self, n):
            log.fetched.append(n)
            out, self._rows = self._rows[:n], self._rows[n:]
            return out

        async def consume(self):
            self._rows = []
            return SimpleNamespace(counters=self._counters)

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

    def driver(uri, auth=None, connection_timeout=None, liveness_check_timeout=None):
        log.uri.append(uri)
        log.auth.append(auth)
        return _Driver()

    monkeypatch.setattr(module, "AsyncGraphDatabase", SimpleNamespace(driver=driver))
    return log


# req: query, cypher, values, graph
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


# req: query, cypher, text values, converted
def test_dates_and_durations_inside_properties_become_text():
    node = Node(g, "4:x:5", 5, ["Event"], {"at": DateTime(2026, 1, 2, 3, 4, 5), "took": Duration(days=2)})
    assert to_cell(node)["properties"] == {"at": "2026-01-02T03:04:05.000000000", "took": "P2D"}


# req: query, cypher, text values, converted
def test_a_point_is_text_not_a_list_of_coordinates():  # a point is a tuple underneath
    assert to_cell(CartesianPoint((1.0, 2.0))) == "CartesianPoint(1.0, 2.0)"
    assert type_name(CartesianPoint((1.0, 2.0))) == "CartesianPoint"


# req: query, cypher, values, labels
def test_labels_are_sorted_in_a_node():  # frozenset order must not leak
    assert to_cell(Node(g, "4:x:9", 9, ["B", "A"], {}))["labels"] == ["A", "B"]


# req: query, cypher, types, first value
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


# req: explorer, neo4j, nodes, quoted
def test_browse_query_quotes_the_label():
    assert browse_query("Person") == "MATCH (n:`Person`) RETURN n"
    assert browse_query("My `odd` Label") == "MATCH (n:`My ``odd`` Label`) RETURN n"
    # Neo4j reads a backslash-u escape before the name: this label would end it and run its own query.
    assert browse_query("X\\u0060) RETURN 1 //") == "MATCH (n:`X\\u005cu0060) RETURN 1 //`) RETURN n"


# req: explorer, neo4j, labels, counts
# req: explorer, tables, estimates, drivers, neo4j
def test_list_tables_lists_labels_with_counts(monkeypatch):
    log = fake_bolt(
        monkeypatch,
        {
            "CALL db.labels()": (["label"], [["Person"], ["Company"]]),
            # Every label's count in one round trip, read from the count store.
            "MATCH (n:`Company`) WITH count(n) AS c RETURN 0 AS i, c"
            " UNION ALL MATCH (n:`Person`) WITH count(n) AS c RETURN 1 AS i, c": (["i", "c"], [[1, 2], [0, 1]]),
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
    assert len(log.runs) == 2  # the labels, then all their counts
    assert log.closed == 1  # one connection for the labels and their counts


# req: connect, neo4j, databases
def test_list_databases_hides_system_and_honours_a_narrowed_config(monkeypatch):
    log = fake_bolt(monkeypatch, {DATABASES: (["name"], [["neo4j"]]), "RETURN 1": (["1"], [[1]])})
    assert asyncio.run(DRIVER.list_databases(CFG)) == DatabasesResult(["neo4j"])
    narrowed = Neo4jConfig("h", 7687, "u", "p", "sales")
    assert asyncio.run(DRIVER.list_databases(narrowed)) == DatabasesResult(["sales"], current="sales")
    assert [(text, database) for text, _, database, _ in log.runs] == [(DATABASES, None), ("RETURN 1", "sales")]


# req: connect, neo4j, bolt
# req: connect, neo4j, no login
def test_connects_over_bolt_with_the_login_or_without_one(monkeypatch):
    log = fake_bolt(monkeypatch, {"RETURN 1": (["1"], [[1]])})
    assert asyncio.run(DRIVER.test(CFG)) == {"ok": True, "message": "Connected — RETURN 1 returned 1"}
    asyncio.run(DRIVER.test(Neo4jConfig("h", 7687, "", "")))
    assert log.uri == ["bolt://h:7687"] * 2
    assert log.auth == [("u", "p"), None]


# req: connect, neo4j, failed
def test_a_failed_connect_is_an_err_not_a_raise(monkeypatch):
    down = ServiceUnavailable("Couldn't connect to h:7687")
    log = fake_bolt(monkeypatch, {DATABASES: down, "RETURN 1": down, "CALL db.labels()": down})
    message = "ServiceUnavailable: Couldn't connect to h:7687"
    assert asyncio.run(DRIVER.list_databases(CFG)) == Err(message)
    assert asyncio.run(DRIVER.list_tables(CFG, "neo4j")) == Err(message)
    assert asyncio.run(DRIVER.test(CFG)) == {"ok": False, "message": message}
    assert log.closed == 3  # the driver is closed after a failure too


NAMES = "MATCH (n) RETURN n.name"
NAME_ROWS = (["n.name"], [["a"], ["b"], ["c"], ["d"]])


# req: query, cypher, paging, as written
# req: query, timeout, applies, drivers
def test_a_page_skips_offset_and_runs_the_query_as_written(monkeypatch):
    log = fake_bolt(monkeypatch, {NAMES: NAME_ROWS})
    r = asyncio.run(DRIVER.run_query(CFG, NAMES, "neo4j", 2, 1, None))
    assert isinstance(r, RowsResult) and r.rows.data == [["b"], ["c"]]
    assert log.runs == [(NAMES, neo4j.READ_ACCESS, "neo4j", query_timeout.get())]
    assert log.fetched == [1, 2]  # the stream is read only as far as the page


# req: query, cypher, paging, skip
def test_a_deep_page_drops_the_skipped_rows_a_thousand_at_a_time(monkeypatch):
    log = fake_bolt(monkeypatch, {NAMES: (["n.name"], [[i] for i in range(2600)])})
    r = asyncio.run(DRIVER.run_query(CFG, NAMES, "neo4j", 2, 2500, None))
    assert isinstance(r, RowsResult) and r.rows.data == [[2500], [2501]]
    assert log.fetched == [1000, 1000, 500, 2]


# req: query, cypher, paging, past the end
def test_paging_past_the_end_is_an_empty_page(monkeypatch):
    fake_bolt(monkeypatch, {NAMES: NAME_ROWS})
    r = asyncio.run(DRIVER.run_query(CFG, NAMES, "neo4j", 2, 10, None))
    assert isinstance(r, RowsResult)
    assert r.rows.meta == [Column("n.name", "")] and r.rows.data == []


def test_a_query_with_no_columns_is_an_empty_result(monkeypatch):
    fake_bolt(monkeypatch, {"CALL db.awaitIndexes()": ([], [])})
    r = asyncio.run(DRIVER.run_query(CFG, "CALL db.awaitIndexes()", "neo4j", 100, 0, None))
    assert isinstance(r, RowsResult) and r.rows.meta == [] and r.rows.data == []


# req: query, cypher, order, columns
def test_order_by_wraps_with_the_columns_in_their_own_order():
    order = "ORDER BY `name` DESC"
    assert sorted_query("MATCH (a) RETURN a.name AS name, a;", ["name", "a"], order, 5, 10) == (
        "CALL () {\nMATCH (a) RETURN a.name AS name, a\n} RETURN `name`, `a` ORDER BY `name` DESC SKIP 10 LIMIT 5"
    )
    assert "RETURN `odd ``key```, `b` ORDER" in sorted_query("RETURN 1", ["odd `key`", "b"], "ORDER BY `b` ASC", 1, 0)


# req: query, cypher, order, prefix
def test_order_by_keeps_a_cypher_prefix_outside_and_drops_a_final_semicolon_before_a_comment():
    order = "ORDER BY `n` ASC"
    assert sorted_query("CYPHER 5 runtime=slotted RETURN 1 AS n; // one", ["n"], order, 1, 0) == (
        "CYPHER 5 runtime=slotted CALL () {\nRETURN 1 AS n // one\n} RETURN `n` ORDER BY `n` ASC SKIP 0 LIMIT 1"
    )
    # A `;` inside a string or a comment stays.
    assert sorted_query("RETURN ';' AS n // a; b", ["n"], order, 1, 0).startswith(
        "CALL () {\nRETURN ';' AS n // a; b\n}"
    )


# req: query, cypher, order, explain
def test_a_sorted_page_takes_its_columns_from_explain(monkeypatch):
    cypher = "MATCH (a) RETURN a.name AS name, a.age AS age"
    wrapped = sorted_query(cypher, ["name", "age"], "ORDER BY `age` ASC", 2, 4)
    log = fake_bolt(
        monkeypatch,
        {f"EXPLAIN {cypher}": (["name", "age"], []), wrapped: (["name", "age"], [["Ada", 34], ["Ben", 41]])},
    )
    r = asyncio.run(DRIVER.run_query(CFG, cypher, "neo4j", 2, 4, [{"name": "age", "dir": "ASC"}]))
    assert isinstance(r, RowsResult) and r.rows.data == [["Ada", 34], ["Ben", 41]]  # the server skipped: none dropped
    assert [text for text, *_ in log.runs] == [f"EXPLAIN {cypher}", wrapped]


# req: query, cypher, order, alias
def test_order_by_reports_the_servers_alias_error(monkeypatch):
    cypher = "MATCH (a) RETURN a.name"
    wrapped = sorted_query(cypher, ["a.name"], "ORDER BY `a.name` ASC", 10, 0)
    refusal = syntax_error("Expression in CALL { RETURN ... } must be aliased (use AS)")
    fake_bolt(monkeypatch, {f"EXPLAIN {cypher}": (["a.name"], []), wrapped: refusal})
    r = asyncio.run(DRIVER.run_query(CFG, cypher, "neo4j", 10, 0, [{"name": "a.name"}]))
    assert r == Err("CypherSyntaxError: Expression in CALL { RETURN ... } must be aliased (use AS)")


# req: query, cypher, order, backtick
def test_sorting_by_a_name_with_a_backtick_is_an_error(monkeypatch):
    log = fake_bolt(monkeypatch, {})
    r = asyncio.run(DRIVER.run_query(CFG, "RETURN 1 AS `a``b`", "neo4j", 10, 0, [{"name": "a`b"}]))
    assert isinstance(r, Err) and "cannot sort by" in r.message
    assert log.uri == []  # refused before connecting


def test_fields_come_from_explain_without_running(monkeypatch):
    log = fake_bolt(monkeypatch, {f"EXPLAIN {NAMES}": (["n.name"], [])})
    r = asyncio.run(DRIVER.describe_query(CFG, NAMES, "neo4j"))
    assert r == FieldsResult([{"name": "n.name", "type": ""}])
    assert [text for text, *_ in log.runs] == [f"EXPLAIN {NAMES}"]


def test_csv_writes_a_node_as_json_text(monkeypatch):
    fake_bolt(monkeypatch, {"MATCH (n) RETURN n, n.name": (["n", "n.name"], [[ada, "Ada"], [None, None]])})
    r = asyncio.run(DRIVER.export_csv(CFG, "MATCH (n) RETURN n, n.name", "neo4j", 10, 0, None))
    assert r == TextResult(
        'n,n.name\n"{""id"": ""4:x:0"", ""labels"": [""Person""], ""properties"": {""name"": ""Ada""}}",Ada\n,'
    )


READS = {
    "run_query": lambda cypher: DRIVER.run_query(CFG, cypher, "neo4j", 10, 0, None),
    "export_csv": lambda cypher: DRIVER.export_csv(CFG, cypher, "neo4j", 10, 0, None),
    "describe_query": lambda cypher: DRIVER.describe_query(CFG, cypher, "neo4j"),
    "run_sql": lambda cypher: DRIVER.run_sql(CFG, cypher, "neo4j", 10),
}


# req: query, cypher, read only, terminate
# req: query, cypher, read only, escapes
@pytest.mark.parametrize("method", sorted(READS))
@pytest.mark.parametrize(
    "cypher",
    [
        "  // note\n terminate transactions 'x'",
        "CYPHER 5 TERMINATE TRANSACTION 'x'",
        "SHOW TRANSACTIONS YIELD transactionId AS t TERMINATE TRANSACTIONS t YIELD message RETURN message",
        # Neo4j decodes a backslash-u escape first: the command spelled with one, and a string ended by one.
        "\\u0054ERMINATE TRANSACTIONS 'x'",
        "SHOW TRANSACTIONS YIELD transactionId AS t WHERE t = 'x\\u0027 TERMINATE TRANSACTIONS t RETURN t //'",
    ],
)
def test_terminate_is_refused_before_it_is_sent(monkeypatch, method, cypher):
    log = fake_bolt(monkeypatch, {})
    assert asyncio.run(READS[method](cypher)) == Err("a query cannot run TERMINATE: it ends other transactions")
    assert log.uri == []


# req: query, cypher, read only, kill
# req: query, cypher, read only, escapes
@pytest.mark.parametrize("method", sorted(READS))
@pytest.mark.parametrize(
    "cypher",
    [
        "CALL dbms.killConnection('bolt-1')",
        "CALL `dbms` . `killConnections`(['bolt-1']) YIELD message RETURN message",
        "CALL dbms.\\u006billConnection('bolt-1')",
    ],
)
def test_killing_connections_is_refused_before_it_is_sent(monkeypatch, method, cypher):
    log = fake_bolt(monkeypatch, {})
    assert asyncio.run(READS[method](cypher)) == Err("a query cannot run killConnection: it ends other connections")
    assert log.uri == []


# req: query, cypher, read only, access mode
@pytest.mark.parametrize("method", sorted(READS))
def test_every_read_runs_in_read_access_mode(monkeypatch, method):
    # The word inside a string is not the command; an escaped backslash before `u` is no escape.
    quoted = "RETURN 'TERMINATE TRANSACTIONS', '\\\\u0027 TERMINATE TRANSACTIONS' AS t"
    reply = (["t"], [["TERMINATE TRANSACTIONS"]])
    log = fake_bolt(monkeypatch, {quoted: reply, f"EXPLAIN {quoted}": (["t"], [])})
    assert not isinstance(asyncio.run(READS[method](quoted)), Err)
    assert [mode for _, mode, *_ in log.runs] == [neo4j.READ_ACCESS]


# req: query, agent, time limit
def test_run_sql_caps_rows_and_time(monkeypatch):
    log = fake_bolt(monkeypatch, {NAMES: NAME_ROWS})
    r = asyncio.run(DRIVER.run_sql(CFG, NAMES, "neo4j", 3))
    assert isinstance(r, RowsResult) and r.rows.data == [["a"], ["b"], ["c"]]
    assert log.runs == [(NAMES, neo4j.READ_ACCESS, "neo4j", RUN_SQL_TIMEOUT_SECONDS)]


# req: scripts, neo4j, transactions
# req: scripts, neo4j, status, counters
# req: scripts, run, time limit, drivers
# req: scripts, run, one connection, drivers
def test_a_script_runs_each_statement_in_write_mode_and_reports_counters(monkeypatch):
    log = fake_bolt(
        monkeypatch,
        {
            "CREATE (:QvTmp {x: 1})": ([], [], SimpleNamespace(nodes_created=1, properties_set=1, labels_added=1)),
            "// then; read it back\nMATCH (n:QvTmp) RETURN n.x AS x": (["x"], [[1]]),
        },
    )
    # Split as Cypher: the `;` inside the comment does not end a statement.
    script = "CREATE (:QvTmp {x: 1}); // then; read it back\nMATCH (n:QvTmp) RETURN n.x AS x"
    first, second = asyncio.run(DRIVER.execute_script(CFG, script, "neo4j"))
    assert (first.ok, first.status, first.rows) == (True, "1 node created, 1 property set, 1 label added", None)
    assert second.ok and second.rows is not None and second.rows.data == [[1]]
    assert [(mode, database, timeout) for _, mode, database, timeout in log.runs] == [
        (neo4j.WRITE_ACCESS, "neo4j", SCRIPT_TIMEOUT_SECONDS)
    ] * 2
    assert log.closed == 1  # one connection for the whole script


# req: scripts, neo4j, status, counters
def test_status_text():
    counters = SimpleNamespace(nodes_created=2, relationships_created=1, properties_set=0)
    assert status_text(counters) == "2 nodes created, 1 relationship created"
    assert status_text(SimpleNamespace(indexes_added=1, properties_set=3)) == "3 properties set, 1 index added"
    assert status_text(SimpleNamespace(nodes_created=0)) == "OK"


# req: scripts, neo4j, rows
# req: scripts, errors, stop, drivers
def test_a_script_stops_at_the_first_failure_and_caps_rows(monkeypatch):
    many = (["i"], [[i] for i in range(SCRIPT_ROW_CAP + 5)])
    log = fake_bolt(monkeypatch, {"UNWIND range(1, 105) AS i RETURN i": many, "RETURN x": syntax_error("no x")})
    results = asyncio.run(DRIVER.execute_script(CFG, "UNWIND range(1, 105) AS i RETURN i; RETURN x; RETURN 3", "neo4j"))
    assert [r.ok for r in results] == [True, False]
    assert results[0].rows is not None and len(results[0].rows.data) == SCRIPT_ROW_CAP and results[0].truncated
    assert results[1].message == "CypherSyntaxError: no x"
    assert len(log.runs) == 2  # the third statement never ran


# req: query, cypher, error
def test_a_server_error_is_its_plain_message(monkeypatch):
    refusal = syntax_error("Variable `x` not defined")
    fake_bolt(monkeypatch, {"RETURN x": refusal, "EXPLAIN RETURN x": refusal})
    message = "CypherSyntaxError: Variable `x` not defined"
    assert asyncio.run(DRIVER.run_query(CFG, "RETURN x", "neo4j", 10, 0, None)) == Err(message)
    assert asyncio.run(DRIVER.describe_query(CFG, "RETURN x", "neo4j")) == Err(message)
    assert asyncio.run(DRIVER.execute_script(CFG, "RETURN x", "neo4j"))[0].message == message


# req: connect, held, reused
def test_a_session_holds_its_driver_between_calls(monkeypatch):
    log = fake_bolt(monkeypatch, {"RETURN 1": (["1"], [[1]])})

    async def go():
        owner.set("s1")
        for _ in range(2):
            await DRIVER.test(CFG)
            await asyncio.gather(*connections._tasks)  # back to idle
        made, closed = len(log.uri), log.closed
        await connections.close_all()
        return made, closed, log.closed

    assert asyncio.run(go()) == (1, 0, 1)  # one driver for both calls, closed at shutdown
