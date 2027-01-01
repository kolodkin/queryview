"""Postgres-specific behavior: run_query builds double-quoted, `_qv`-aliased
paginated SQL (asyncpg is monkeypatched — no server). Registry conformance,
config round-trip, and validation are covered by test_driver_contract; live
connect/query/describe by e2e."""

from __future__ import annotations

import asyncio
import json
from decimal import Decimal
from types import SimpleNamespace

import pytest

from queryview.drivers.base import (
    SCRIPT_ROW_CAP,
    SCRIPT_TIMEOUT_SECONDS,
    Column,
    DatabasesResult,
    Err,
    RowsResult,
    TablesResult,
    TextResult,
    query_timeout,
)
from queryview.drivers.held import connections, owner
from queryview.drivers.postgres import PgConfig, PostgresDriver, _raw_connect, _raw_connect_bootstrap


def test_run_query_builds_aliased_double_quoted_sql(monkeypatch):
    d = PostgresDriver()
    captured = {}

    class _Stmt:
        def get_attributes(self):
            class _A:
                name = "name"

                class type:  # noqa: N801
                    name = "text"

            return (_A(),)

        async def fetch(self):
            return [["alpha"]]

    class _Txn:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    class _Conn:
        def transaction(self, readonly=False):
            captured["readonly"] = readonly
            return _Txn()

        async def prepare(self, sql):
            captured["sql"] = sql
            return _Stmt()

        async def close(self):
            pass

    async def fake_connect(c, database, command_timeout=None):
        captured["database"] = database
        return _Conn()

    monkeypatch.setattr("queryview.drivers.postgres._raw_connect", fake_connect)
    r = asyncio.run(
        d.run_query(
            PgConfig("h", 5432, "u", ""), "SELECT name FROM t;", "mydb", 50, 10, [{"name": "name", "dir": "ASC"}]
        )
    )
    assert isinstance(r, RowsResult)
    assert r.rows.meta == [Column("name", "text")]
    assert r.rows.data == [["alpha"]]
    assert captured["database"] == "mydb"
    assert captured["readonly"] is True  # a SELECT calling a function that writes is refused
    assert captured["sql"] == ('SELECT * FROM (\nSELECT name FROM t\n) AS _qv ORDER BY "name" ASC LIMIT 50 OFFSET 10')

    csv = asyncio.run(d.export_csv(PgConfig("h", 5432, "u", ""), "SELECT name FROM t", "mydb", 50, 10, None))
    assert isinstance(csv, TextResult) and csv.text == "name\nalpha"


# req: explorer, tables, estimates, drivers, postgres
def test_list_tables_queries_public_schema_with_estimates(monkeypatch):
    d = PostgresDriver()
    captured = {}

    class _Conn:
        async def fetch(self, sql):
            if "pg_constraint" in sql:
                return []  # no primary keys: see test_list_tables_reports_usable_keys
            captured["sql"] = sql
            return [
                {"name": "items", "rows": 3, "bytes": 16384, "view": False},
                {"name": "fresh", "rows": None, "bytes": 8192, "view": False},  # never analyzed
                {"name": "v_items", "rows": None, "bytes": 0, "view": True},
            ]

        async def close(self):
            pass

    async def fake_connect(c, database, command_timeout=None):
        captured["database"] = database
        return _Conn()

    monkeypatch.setattr("queryview.drivers.postgres._raw_connect", fake_connect)
    r = asyncio.run(d.list_tables(PgConfig("h", 5432, "u", ""), "mydb"))
    assert isinstance(r, TablesResult) and r.tables == [
        {"name": "items", "rows": 3, "bytes": 16384, "view": False},
        {"name": "fresh", "rows": None, "bytes": 8192, "view": False},
        {"name": "v_items", "rows": None, "bytes": 0, "view": True},
    ]
    assert captured["database"] == "mydb"
    assert "nspname = 'public'" in captured["sql"]
    assert "reltuples" in captured["sql"] and "pg_total_relation_size" in captured["sql"]


def _fake_pg(monkeypatch, captured):
    """One fake connection whose prepared statements return rows for SELECTs
    (through a cursor, as the script path reads them), a command tag otherwise,
    and raise for a `missing` table."""

    class _Cursor:
        def __init__(self, stmt):
            self.stmt = stmt

        async def fetch(self, n):
            captured["cursor_fetch"] = n
            if "missing" in self.stmt.sql:
                raise RuntimeError('relation "missing" does not exist')
            return [[1], [2]]

    class _CursorFactory:
        def __init__(self, stmt):
            self.stmt = stmt

        def __await__(self):
            async def _make():
                assert captured.get("in_tx"), "a cursor needs a transaction"
                return _Cursor(self.stmt)

            return _make().__await__()

    class _Stmt:
        def __init__(self, sql):
            self.sql = sql

        def cursor(self):
            return _CursorFactory(self)

        def get_attributes(self):
            if not self.sql.startswith("SELECT"):
                return ()

            class _A:
                name = "id"

                class type:  # noqa: N801
                    name = "int4"

            return (_A(),)

        async def fetch(self):
            if "missing" in self.sql:
                raise RuntimeError('relation "missing" does not exist')
            return [[1], [2]] if self.sql.startswith("SELECT") else []

        def get_statusmsg(self):
            return "INSERT 0 2"

    class _Tx:
        async def __aenter__(self):
            captured["in_tx"] = True

        async def __aexit__(self, *exc):
            captured["in_tx"] = False

    class _Conn:
        def is_in_transaction(self):
            return captured.get("in_tx", False)

        def transaction(self):
            return _Tx()

        async def prepare(self, sql):
            captured.setdefault("statements", []).append(sql)
            return _Stmt(sql)

        async def close(self):
            captured["closed"] = captured.get("closed", 0) + 1

    async def fake_connect(c, database, command_timeout=None):
        captured["connects"] = captured.get("connects", 0) + 1
        captured["database"] = database
        captured["command_timeout"] = command_timeout
        return _Conn()

    monkeypatch.setattr("queryview.drivers.postgres._raw_connect", fake_connect)


# req: scripts, run, one connection, drivers
# req: scripts, run, time limit, drivers
# req: scripts, rows, cap, postgres
def test_execute_script_runs_statements_on_one_connection(monkeypatch):
    d = PostgresDriver()
    captured = {}
    _fake_pg(monkeypatch, captured)
    results = asyncio.run(
        d.execute_script(PgConfig("h", 5432, "u", ""), "INSERT INTO t VALUES (1), (2); SELECT id FROM t", "mydb")
    )
    assert captured["connects"] == 1 and captured["closed"] == 1 and captured["database"] == "mydb"
    assert captured["statements"] == ["INSERT INTO t VALUES (1), (2)", "SELECT id FROM t"]
    # Rows are read through a cursor up to the cap, so a big SELECT never
    # lands whole in the backend; a statement may run longer than a probe.
    assert captured["cursor_fetch"] == SCRIPT_ROW_CAP + 1
    assert captured["command_timeout"] == SCRIPT_TIMEOUT_SECONDS
    assert [r.ok for r in results] == [True, True]
    # A statement with no result columns reports Postgres's command tag.
    assert results[0].rows is None and results[0].status == "INSERT 0 2"
    assert results[1].rows is not None
    assert results[1].rows.meta == [Column("id", "int4")] and results[1].rows.data == [[1], [2]]


# req: scripts, errors, stop, drivers
def test_execute_script_stops_at_the_first_error(monkeypatch):
    d = PostgresDriver()
    captured = {}
    _fake_pg(monkeypatch, captured)
    results = asyncio.run(
        d.execute_script(PgConfig("h", 5432, "u", ""), "SELECT 1; SELECT * FROM missing; SELECT 2", "mydb")
    )
    assert captured["statements"] == ["SELECT 1", "SELECT * FROM missing"]
    assert [r.ok for r in results] == [True, False]
    assert "missing" in results[1].message and results[1].sql == "SELECT * FROM missing"
    assert captured["closed"] == 1


# req: scripts, errors, connect
def test_execute_script_reports_a_failed_connect_against_the_script(monkeypatch):
    d = PostgresDriver()

    async def fake_connect(c, database, command_timeout=None):
        raise RuntimeError("connection refused")

    monkeypatch.setattr("queryview.drivers.postgres._raw_connect", fake_connect)
    results = asyncio.run(d.execute_script(PgConfig("h", 5432, "u", ""), "SELECT 1; SELECT 2", "mydb"))
    assert len(results) == 1 and results[0].ok is False and "refused" in results[0].message


def test_errors_become_err(monkeypatch):
    d = PostgresDriver()

    async def fake_connect(c, database, command_timeout=None):
        raise RuntimeError("refused")

    monkeypatch.setattr("queryview.drivers.postgres._raw_connect", fake_connect)
    cfg = PgConfig("h", 5432, "u", "")
    assert asyncio.run(d.list_databases(cfg)) == Err("RuntimeError: refused")
    assert asyncio.run(d.list_tables(cfg, "db")) == Err("RuntimeError: refused")
    assert asyncio.run(d.run_query(cfg, "SELECT 1", "db", 10, 0, None)) == Err("RuntimeError: refused")
    assert asyncio.run(d.export_csv(cfg, "SELECT 1", "db", 10, 0, None)) == Err("RuntimeError: refused")
    assert asyncio.run(d.describe_query(cfg, "SELECT 1", "db")) == Err("RuntimeError: refused")


def test_to_rows_decodes_json_columns():
    from queryview.drivers.postgres import _to_rows

    def attr(name, type_name):
        return SimpleNamespace(name=name, type=SimpleNamespace(name=type_name))

    attrs = (attr("doc", "jsonb"), attr("raw", "json"), attr("docs", "_jsonb"), attr("note", "text"))
    records = [
        ['{"a": [1, 9007199254740993], "f": 0.10000000000000000001}', "[1, 2]", ['{"x": 1}', None], '{"x": 1}'],
        [None, None, None, None],
    ]
    assert _to_rows(attrs, records).data == [
        [{"a": [1, "9007199254740993"], "f": "0.10000000000000000001"}, [1, 2], [{"x": 1}, None], '{"x": 1}'],
        [None, None, None, None],
    ]
    assert _to_rows(attrs, records, decode_json=False).data[0][0] == records[0][0]


# req: query, agent, read only
# req: query, agent, time limit
def test_run_sql_runs_as_written_in_a_read_only_transaction(monkeypatch):
    captured = {}

    class _Cursor:
        async def fetch(self, n):
            captured["n"] = n
            return [["alpha"]]

    class _Stmt:
        def get_attributes(self):
            class _A:
                name = "name"

                class type:  # noqa: N801
                    name = "text"

            return (_A(),)

        async def cursor(self):
            return _Cursor()

    class _Txn:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    class _Conn:
        def transaction(self, readonly=False):
            captured["readonly"] = readonly
            return _Txn()

        async def execute(self, sql):
            captured["timeout"] = sql

        async def prepare(self, sql):
            captured["sql"] = sql
            return _Stmt()

        async def close(self):
            pass

    async def fake_connect(c, database, command_timeout=None):
        return _Conn()

    monkeypatch.setattr("queryview.drivers.postgres._raw_connect", fake_connect)
    r = asyncio.run(PostgresDriver().run_sql(PgConfig("h", 5432, "u", ""), "SHOW search_path", "mydb", 11))
    assert isinstance(r, RowsResult) and r.rows.data == [["alpha"]]
    assert captured == {
        "readonly": True,
        "timeout": "SET LOCAL statement_timeout = 60000",
        "sql": "SHOW search_path",
        "n": 11,
    }


def test_run_sql_refuses_copy_and_do_before_connecting(monkeypatch):
    # COPY … TO a file or PROGRAM, and a DO block running one, work inside a read-only transaction.
    async def fake_connect(*args, **kwargs):
        raise AssertionError("connected")

    monkeypatch.setattr("queryview.drivers.postgres._raw_connect", fake_connect)
    for sql in (
        "COPY (SELECT 1) TO '/tmp/out.csv'",
        "  -- note\n copy t TO PROGRAM 'cat'",
        "DO $$ BEGIN EXECUTE 'COPY t TO ''/tmp/x'''; END $$",
    ):
        r = asyncio.run(PostgresDriver().run_sql(PgConfig("h", 5432, "u", ""), sql, "mydb", 10))
        assert isinstance(r, Err) and "refuses COPY and DO" in r.message


# req: query, timeout, applies, drivers
def test_connects_within_the_query_timeout(monkeypatch):
    """Connecting and, unless a longer run asks otherwise, each statement take
    the session's query timeout."""
    seen = []

    async def fake_connect(**kwargs):
        seen.append(kwargs)

    monkeypatch.setattr("queryview.drivers.postgres.asyncpg.connect", fake_connect)
    token = query_timeout.set(45)
    try:
        asyncio.run(_raw_connect(PgConfig("h", 5432, "u", ""), "mydb"))
        asyncio.run(_raw_connect(PgConfig("h", 5432, "u", ""), "mydb", SCRIPT_TIMEOUT_SECONDS))
    finally:
        query_timeout.reset(token)
    assert (seen[0]["timeout"], seen[0]["command_timeout"]) == (45, 45)
    assert (seen[1]["timeout"], seen[1]["command_timeout"]) == (45, SCRIPT_TIMEOUT_SECONDS)


def test_bootstrap_stops_at_the_first_connect_timeout(monkeypatch):
    """A host that is not answering fails once, within the query timeout, not
    once per candidate database."""
    attempts = []

    async def fake_connect(c, database, command_timeout=None):
        attempts.append(database)
        raise TimeoutError

    monkeypatch.setattr("queryview.drivers.postgres._raw_connect", fake_connect)
    with pytest.raises(TimeoutError):
        asyncio.run(_raw_connect_bootstrap(PgConfig("h", 5432, "u", "")))
    assert attempts == ["u"]


# req: connect, add, named database, only
def test_a_named_database_is_the_only_one_tested_and_listed(monkeypatch):
    attempts = []

    class FakeConn:
        async def fetchval(self, sql):
            return 1

        async def execute(self, sql):
            pass

        async def close(self):
            pass

    async def fake_connect(c, database, command_timeout=None):
        attempts.append(database)
        return FakeConn()

    monkeypatch.setattr("queryview.drivers.postgres._raw_connect", fake_connect)
    d = PostgresDriver()
    cfg = PgConfig("h", 5432, "u", "", "sales_reporting")
    assert asyncio.run(d.test(cfg))["ok"] is True
    assert asyncio.run(d.list_databases(cfg)) == DatabasesResult(["sales_reporting"], current="sales_reporting")
    assert attempts == ["sales_reporting", "sales_reporting"]


def test_a_saved_config_with_a_dropped_key_still_loads():
    data = {"host": "h", "port": 5432, "username": "u", "password": "", "show_all_databases": True}
    assert PostgresDriver().config_from_dict(data) == PgConfig("h", 5432, "u", "")


_PKS = [
    ("orders", "id", "bigint", "int8"),
    ("customers", "id", "integer", "int4"),
    ("order_lines", "order_id", "bigint", "int8"),
    ("order_lines", "line_no", "integer", "int4"),
    ("events", "at", "timestamp with time zone", "timestamptz"),
    ("staff", "id", "integer", "int4"),
    ('Order "Items"', "id", "integer", "int4"),
    ("line_notes", "id", "integer", "int4"),
    ("tags", "id", "integer", "int4"),  # no foreign key touches it
]  # `notes` has no primary key
_FKS = [
    ("orders_customer_fkey", "orders", ["customer_id"], "customers", ["id"]),
    ("lines_order_fkey", "order_lines", ["order_id"], "orders", ["id"]),
    ("events_order_fkey", "events", ["order_id"], "orders", ["id"]),
    ("items_order_fkey", 'Order "Items"', ["order_id"], "orders", ["id"]),
    ("staff_manager_fkey", "staff", ["manager_id"], "staff", ["id"]),
    ("notes_line_fkey", "line_notes", ["order_id", "line_no"], "order_lines", ["order_id", "line_no"]),
]


_PG_TABLES = ["orders", "order_lines", "events", "notes", "tags"]


class _Attr:
    def __init__(self, name):
        self.name, self.type = name, type("T", (), {"name": "text"})


class _Stmt:
    """A prepared statement answering `rows`, dicts of one shape."""

    def __init__(self, captured, sql, rows):
        captured["sql"].append(sql)
        self.captured, self.rows = captured, rows

    def get_attributes(self):
        return [_Attr(n) for n in (self.rows[0] if self.rows else {})]

    async def fetch(self, *args):
        self.captured["args"].extend(args)
        return [list(r.values()) for r in self.rows]


def _fake_graph(monkeypatch, captured, row=None, links=()):
    """A fake connection over the catalog above: `row` is the picked row
    (None: no such row), `links` (end, row, key) what each end's statement returns."""
    captured.update(sql=[], args=[], catalog=0)
    monkeypatch.setattr("queryview.drivers.rowgraph.catalogs", {})

    class _Txn:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    class _Conn:
        def transaction(self, readonly=False):
            captured["readonly"] = readonly
            return _Txn()

        async def fetch(self, sql, *args):
            if "contype = 'p'" in sql:
                captured["catalog"] += 1
                return [dict(zip(("table", "column", "type", "typname"), r, strict=True)) for r in _PKS]
            if "contype = 'f'" in sql:
                captured["fk_sql"] = sql
                return [
                    dict(zip(("name", "child", "child_cols", "parent", "parent_cols"), r, strict=True)) for r in _FKS
                ]
            if "pg_class" in sql:
                return [{"name": n, "rows": 1, "bytes": 1, "view": False} for n in _PG_TABLES]
            captured["sql"].append(sql)
            captured["args"].extend(args)
            if "row_to_json" in sql:  # every end at once; `end` counts from 1
                return [{"b": i - 1, "k": k, "p": r if isinstance(r, str) else json.dumps(r)} for i, r, k in links]
            return [{"key": k} for _, _, k in links]

        async def prepare(self, sql):
            return _Stmt(captured, sql, [] if row is None else [row])

        async def close(self):
            pass

    async def fake_connect(c, database, command_timeout=None):
        return _Conn()

    monkeypatch.setattr("queryview.drivers.postgres._raw_connect", fake_connect)
    return PostgresDriver(), PgConfig("h", 5432, "u", "")


# req: explorer, row graph, key, listed
def test_list_tables_reports_usable_keys(monkeypatch):
    d, cfg = _fake_graph(monkeypatch, {})
    r = asyncio.run(d.list_tables(cfg, "shop"))
    assert isinstance(r, TablesResult)
    tables = {t["name"]: t for t in r.tables}
    assert tables["orders"]["key"] == ["id"]
    assert tables["order_lines"]["key"] == ["order_id", "line_no"]
    assert "key" not in tables["events"] and "key" not in tables["notes"]
    assert "key" not in tables["tags"]  # keyed, but no foreign key links it


_ORDER = {"id": 42, "customer_id": 7}


# req: explorer, row graph, around, shape
# req: explorer, row graph, around, node
# req: explorer, row graph, around, node id
# req: explorer, row graph, around, relationship
# req: explorer, row graph, around, quoted
def test_around_returns_the_row_and_both_sides(monkeypatch):
    captured = {}
    links = [(1, {"id": 7, "name": "Ada"}, ["7"]), (2, {"order_id": 42, "line_no": 1, "price": 9.5}, ["42", "1"])]
    d, cfg = _fake_graph(monkeypatch, captured, _ORDER, links)
    r = asyncio.run(d.around(cfg, "shop", '["orders","42"]', 300))
    assert isinstance(r, RowsResult)
    assert [(c.name, c.type) for c in r.rows.meta] == [("n", "Node"), ("r", "Relationship"), ("m", "Node")]
    n, out, m = r.rows.data[0]
    assert n == {"id": '["orders","42"]', "labels": ["orders"], "properties": {"id": 42, "customer_id": 7}}
    assert out == {
        "id": '["orders_customer_fkey",["orders","42"],["customers","7"]]',
        "type": "orders_customer_fkey",
        "start": '["orders","42"]',
        "end": '["customers","7"]',
        "properties": {},
    }
    assert m == {"id": '["customers","7"]', "labels": ["customers"], "properties": {"id": 7, "name": "Ada"}}
    _, incoming, line = r.rows.data[1]
    assert incoming["type"] == "lines_order_fkey"
    assert incoming["start"] == '["order_lines","42","1"]' and incoming["end"] == '["orders","42"]'
    assert line["id"] == '["order_lines","42","1"]'  # a composite key, in key order
    assert line["properties"] == {"order_id": 42, "line_no": 1, "price": "9.5"}  # a non-integer number as text
    assert captured["readonly"] is True
    assert 300 in captured["args"] and "42" in captured["args"]
    assert not any("42" in s for s in captured["sql"])  # bound, never spliced
    # every column of a composite key is in the other row's id
    assert 'ARRAY[o."order_id"::text, o."line_no"::text]' in captured["sql"][1]
    assert len(captured["sql"]) == 2  # the row, then every end in one statement


# req: explorer, row graph, around, alone
def test_around_a_row_with_no_relationships_is_one_row_of_nulls(monkeypatch):
    d, cfg = _fake_graph(monkeypatch, {}, _ORDER)
    r = asyncio.run(d.around(cfg, "shop", '["orders","42"]', 300))
    assert isinstance(r, RowsResult)
    assert [row[1:] for row in r.rows.data] == [[None, None]] and r.rows.data[0][0]["id"] == '["orders","42"]'


# req: explorer, row graph, around, self
def test_around_self_reference_draws_manager_and_reports_once(monkeypatch):
    links = [(1, {"id": 1, "manager_id": None}, ["1"]), (2, {"id": 3, "manager_id": 2}, ["3"])]
    captured = {}
    d, cfg = _fake_graph(monkeypatch, captured, {"id": 2, "manager_id": 1}, links)
    r = asyncio.run(d.around(cfg, "shop", '["staff","2"]', 300))
    assert isinstance(r, RowsResult)
    up, down = r.rows.data[0][1], r.rows.data[1][1]
    assert (up["start"], up["end"]) == ('["staff","2"]', '["staff","1"]')
    assert (down["start"], down["end"]) == ('["staff","3"]', '["staff","2"]')
    assert up["id"] != down["id"]
    assert captured["sql"][1].count("UNION ALL") == 1  # both ends of the key, in one statement


# req: explorer, row graph, around, quoted
def test_around_quotes_identifiers(monkeypatch):
    captured = {}
    d, cfg = _fake_graph(monkeypatch, captured, {"id": 5, "order_id": 42})
    asyncio.run(d.around(cfg, "shop", '["Order \\"Items\\"","5"]', 300))
    assert all('"Order ""Items"""' in s for s in captured["sql"])
    assert not any('Order "Items"' in s for s in captured["sql"])


# req: explorer, row graph, key, unusable
def test_around_skips_a_neighbour_table_without_a_usable_key(monkeypatch):
    captured = {}
    d, cfg = _fake_graph(monkeypatch, captured, _ORDER)
    asyncio.run(d.around(cfg, "shop", '["orders","42"]', 300))
    assert any('"order_lines"' in s for s in captured["sql"]) and not any('"events"' in s for s in captured["sql"])


# req: explorer, row graph, around, refused
@pytest.mark.parametrize(
    "node_id, message",
    [
        ("nope", "invalid node id"),
        ('["orders"]', "invalid node id"),
        ('{"a":1}', "invalid node id"),
        ('["orders",42]', "invalid node id"),
        ('["orders","1","2"]', "no such table or key"),
        ('["notes","1"]', "no such table or key"),
        ('["events","2026-01-01"]', "no such table or key"),
    ],
)
def test_around_rejects_an_unusable_id(monkeypatch, node_id, message):
    captured = {}
    d, cfg = _fake_graph(monkeypatch, captured, _ORDER)
    r = asyncio.run(d.around(cfg, "shop", node_id, 300))
    assert isinstance(r, Err) and r.message == message
    assert captured["sql"] == []  # nothing fetched


# req: explorer, row graph, around, refused
def test_around_a_deleted_row_is_row_not_found(monkeypatch):
    d, cfg = _fake_graph(monkeypatch, {})
    r = asyncio.run(d.around(cfg, "shop", '["orders","42"]', 300))
    assert isinstance(r, Err) and r.message == "row not found"


# req: explorer, row graph, around, composite
def test_around_matches_every_column_of_a_composite_key(monkeypatch):
    captured = {}
    d, cfg = _fake_graph(monkeypatch, captured, {"order_id": 42, "line_no": 1})
    asyncio.run(d.around(cfg, "shop", '["order_lines","42","1"]', 300))
    picked = 't."order_id" = $1::text::bigint AND t."line_no" = $2::text::integer'
    assert picked in captured["sql"][0] and picked in captured["sql"][1]
    assert any('ON o."order_id" = t."order_id" AND o."line_no" = t."line_no"' in s for s in captured["sql"])
    assert all(b.endswith("LIMIT $3)") for b in captured["sql"][1].split(" UNION ALL "))
    assert captured["args"][:5] == ["42", "1", "42", "1", 300]  # the row, then each end's


# req: explorer, row graph, around, values
def test_around_values_survive_the_browser_like_a_page_row(monkeypatch):
    big = (
        '{"id":7,"ref":9007199254740993,"amount":1234.50,"rate":1.5,"raw":"\\\\x6869","on":"2026-01-02T03:04:05+00:00"}'
    )
    d, cfg = _fake_graph(monkeypatch, {}, {"id": 42, "customer_id": 7, "total": Decimal("0.10")}, [(1, big, ["7"])])
    r = asyncio.run(d.around(cfg, "shop", '["orders","42"]', 300))
    assert isinstance(r, RowsResult)
    n, _, m = r.rows.data[0]
    assert n["properties"]["total"] == "0.10"  # the picked row as /api/db/query writes it
    # A neighbour as its row_to_json: a big integer and any other number as text, bytea as hex.
    assert m["properties"] == {
        "id": 7,
        "ref": "9007199254740993",
        "amount": "1234.50",
        "rate": "1.5",
        "raw": "\\x6869",
        "on": "2026-01-02T03:04:05+00:00",
    }


# req: explorer, row graph, key, partitioned
def test_around_reads_a_partitioned_key_once(monkeypatch):
    captured = {}
    d, cfg = _fake_graph(monkeypatch, captured, _ORDER)
    asyncio.run(d.around(cfg, "shop", '["orders","42"]', 300))
    assert "k.conparentid = 0" in captured["fk_sql"]  # not once more per partition


# req: explorer, row graph, linked, page
def test_linked_returns_the_ids_that_have_a_link(monkeypatch):
    captured = {}
    d, cfg = _fake_graph(monkeypatch, captured, links=[(None, None, ["42"])])
    r = asyncio.run(d.linked(cfg, "shop", ['["orders","42"]', '["orders","43"]']))
    assert r == ['["orders","42"]']
    (sql,) = captured["sql"]
    assert "unnest($1::text[]) AS p(c1)" in sql and 't."id" = p.c1::bigint' in sql
    assert sql.count("EXISTS") == 3  # customers, order_lines, Order "Items"; not events
    assert captured["args"] == [["42", "43"]] and captured["readonly"] is True


# req: explorer, row graph, linked, composite
def test_linked_matches_every_column_of_a_composite_key(monkeypatch):
    captured = {}
    d, cfg = _fake_graph(monkeypatch, captured, links=[(None, None, ["42", "2"])])
    r = asyncio.run(d.linked(cfg, "shop", ['["order_lines","42","1"]', '["order_lines","42","2"]']))
    assert r == ['["order_lines","42","2"]']
    assert "unnest($1::text[], $2::text[]) AS p(c1, c2)" in captured["sql"][0]
    assert 't."order_id" = p.c1::bigint AND t."line_no" = p.c2::integer' in captured["sql"][0]
    assert captured["args"] == [["42", "42"], ["1", "2"]]


# req: explorer, row graph, linked, none
def test_linked_asks_nothing_for_no_ids_or_a_table_no_key_touches(monkeypatch):
    captured = {}
    d, cfg = _fake_graph(monkeypatch, captured)
    assert asyncio.run(d.linked(cfg, "shop", [])) == []
    assert asyncio.run(d.linked(cfg, "shop", ['["tags","1"]'])) == []
    assert captured["sql"] == []


# req: explorer, row graph, linked, refused
@pytest.mark.parametrize(
    "ids, message",
    [
        (["nope"], "invalid node id"),
        (['["orders","1"]', '["customers","1"]'], "invalid node id"),  # one table a call
        (['["notes","1"]'], "no such table or key"),
        (['["orders","1","2"]'], "no such table or key"),
    ],
)
def test_linked_rejects_unusable_ids(monkeypatch, ids, message):
    captured = {}
    d, cfg = _fake_graph(monkeypatch, captured)
    r = asyncio.run(d.linked(cfg, "shop", ids))
    assert isinstance(r, Err) and r.message == message and captured["sql"] == []


# req: explorer, row graph, catalog
def test_the_catalog_is_read_once_until_the_table_list_reloads(monkeypatch):
    captured = {}
    d, cfg = _fake_graph(monkeypatch, captured, _ORDER)
    asyncio.run(d.around(cfg, "shop", '["orders","42"]', 300))
    asyncio.run(d.around(cfg, "shop", '["orders","42"]', 300))
    asyncio.run(d.linked(cfg, "shop", ['["orders","42"]']))
    assert captured["catalog"] == 1
    asyncio.run(d.around(cfg, "other", '["orders","42"]', 300))  # another database
    assert captured["catalog"] == 2
    asyncio.run(d.list_tables(cfg, "shop"))  # a reload reads it afresh
    asyncio.run(d.around(cfg, "shop", '["orders","42"]', 300))
    assert captured["catalog"] == 3


# req: connect, held, reused
# req: connect, held, separate
def test_a_session_holds_one_connection_for_reads_and_another_for_scripts(monkeypatch):
    opened, executed = [], []

    class _Stmt:
        def get_attributes(self):
            return ()

        async def fetch(self):
            return []

        def get_statusmsg(self):
            return "BEGIN"

    class _Txn:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    class _Conn:
        def __init__(self, n):
            self.n, self.in_transaction = n, False

        def is_closed(self):
            return False

        def is_in_transaction(self):
            return self.in_transaction

        def transaction(self, readonly=False):
            return _Txn()

        async def prepare(self, sql):
            self.in_transaction = sql == "BEGIN"
            return _Stmt()

        async def execute(self, sql):
            executed.append((self.n, sql))

        _stmts_to_close = {"gone"}

        async def reload_schema_state(self):
            pass

        async def close(self):
            pass

    async def fake_connect(c, database, command_timeout=None):
        opened.append(command_timeout)
        return _Conn(len(opened))

    monkeypatch.setattr("queryview.drivers.postgres._raw_connect", fake_connect)
    d, cfg = PostgresDriver(), PgConfig("h", 5432, "u", "")

    async def go():
        owner.set("s1")
        for _ in range(2):
            await d.run_query(cfg, "SELECT 1", "shop", 10, 0, None)
            await d.execute_script(cfg, "BEGIN", "shop")
            await asyncio.gather(*connections._tasks)  # the reset, then back to idle
        await connections.close_all()

    asyncio.run(go())
    assert opened == [None, SCRIPT_TIMEOUT_SECONDS]  # two connects for four calls
    # The script's open transaction is rolled back before its connection is used again.
    assert executed == [(1, "DISCARD ALL"), (2, "ROLLBACK"), (2, "DISCARD ALL")] * 2


_TREE = (
    "({QUERY :hasAggs false :cteList <> :rtable ({RANGETBLENTRY :rtekind 0 :relid 70}) :targetList "
    "({TARGETENTRY :expr {VAR :varno 1 :varattno 1 :varlevelsup 0} :resno 1}) "
    ":groupClause <> :groupingSets <> :setOperations <>})"
)
_ORDERS_PLAN = {"nodes": [{"table": "orders", "key": [0], "columns": [("id", 0)]}], "links": []}


def _fake_script(monkeypatch, fail=False, twins=None):
    """A fake connection whose SELECTs return ids of `orders`. Returns what was sent on it, in order."""
    sent: list[str] = []
    monkeypatch.setattr("queryview.drivers.rowgraph.catalogs", {})

    class _Prepared(_Stmt):
        async def cursor(self):
            return self

        def get_statusmsg(self):
            return "OK"

    class _Conn:
        def is_in_transaction(self):
            return False

        def transaction(self, readonly=False):
            return _Tx()

        async def execute(self, sql):
            sent.append(sql)

        async def prepare(self, sql):
            sent.append(sql)
            return _Prepared({"sql": [], "args": []}, sql, [{"id": 42}] if sql.startswith("SELECT") else [])

        async def fetch(self, sql):
            if "contype = 'p'" in sql:
                sent.append("keys")
                return [{"table": "orders", "column": "id", "type": "integer", "typname": "int4"}]
            if "contype = 'f'" in sql:
                return []
            if "pg_rewrite" in sql:
                return [{"tree": _TREE, "columns": '[["70", 1, "orders", "id"]]', "twins": twins}]
            sent.append(sql)
            if fail:
                raise RuntimeError("permission denied to create temporary tables")
            return []

        async def close(self):
            pass

    class _Tx:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    async def fake_connect(c, database, command_timeout=None):
        return _Conn()

    monkeypatch.setattr("queryview.drivers.postgres._raw_connect", fake_connect)
    return sent


def _script(sql, read_only=False):
    return asyncio.run(PostgresDriver().execute_script(PgConfig("h", 1, "u", "", read_only=read_only), sql, "shop"))


def _graph(sql, read_only=False, columns=(("id", "text"),)):
    config = PgConfig("h", 1, "u", "", read_only=read_only)
    return asyncio.run(PostgresDriver().script_graph(config, sql, "shop", [Column(*c) for c in columns]))


# req: scripts, sql graph, asked, run
def test_a_run_sends_no_query_for_the_graph(monkeypatch):
    sent = _fake_script(monkeypatch)
    for read_only in (False, True):
        _script("SELECT id FROM orders", read_only)
    assert [s for s in sent if not s.startswith("SET LOCAL")] == ["SELECT id FROM orders"] * 2


# req: scripts, sql graph, postgres, view
# req: scripts, sql graph, postgres, bounded
def test_a_scripts_last_rows_get_a_graph_from_a_view_rolled_back(monkeypatch):
    sent = _fake_script(monkeypatch)
    assert _graph("DELETE FROM orders; SELECT id FROM orders -- all") == _ORDERS_PLAN
    assert sent == [
        "BEGIN READ WRITE; SET LOCAL statement_timeout = 2000",
        "SELECT id FROM orders -- all",  # prepared, never fetched
        "keys",
        "CREATE TEMP VIEW _qv_sources (c0) AS SELECT id FROM orders -- all",
        "ROLLBACK",
    ]


# req: scripts, sql graph, postgres, failed
def test_a_refused_view_gives_the_error_and_rolls_back(monkeypatch):
    sent = _fake_script(monkeypatch, fail=True)
    assert _graph("SELECT id FROM orders") == Err("RuntimeError: permission denied to create temporary tables")
    assert sent[-1] == "ROLLBACK"


# req: scripts, sql graph, postgres, read only
def test_a_read_only_connection_gets_a_graph(monkeypatch):
    _fake_script(monkeypatch)
    assert _graph("SELECT id FROM orders", read_only=True) == _ORDERS_PLAN


# req: scripts, sql graph, postgres, catalog
def test_each_lookup_reads_the_keys(monkeypatch):
    sent = _fake_script(monkeypatch)
    _graph("SELECT id FROM orders")
    _graph("SELECT id FROM orders")
    assert sent.count("keys") == 2


def _reason(sql, **kw):
    r = _graph(sql, **kw)
    assert isinstance(r, Err)
    return r.message


# req: scripts, sql graph, unsure, changed
def test_columns_other_than_the_results_give_no_graph(monkeypatch):
    _fake_script(monkeypatch)
    for columns in ([("id", "int4")], [("key", "text")], [("id", "text"), ("note", "text")]):
        assert "changed since the run" in _reason("SELECT id FROM orders", columns=columns)


# req: scripts, sql graph, unsure, namesake
def test_a_namesake_gives_no_graph_when_other_statements_ran_first(monkeypatch):
    _fake_script(monkeypatch, twins=["orders"])
    assert "several schemas have orders" in _reason("SELECT set_path(); SELECT id FROM orders")
    assert _graph("SELECT id FROM orders") == _ORDERS_PLAN  # the login's own search_path, both times


# req: scripts, sql graph, unsure, temporary
@pytest.mark.parametrize(
    "first",
    [
        "CREATE TEMP TABLE orders (id int)",
        "SELECT 1 AS id INTO temporary orders",
        'CREATE TABLE "pg_temp".orders (id int)',
        "DO $$ BEGIN CREATE TEMP TABLE orders (id int); END $$",
    ],
)
def test_temporary_tables_give_no_graph(monkeypatch, first):
    sent = _fake_script(monkeypatch)
    assert "temporary tables" in _reason(f"{first}; SELECT id FROM orders")
    assert sent == []


# req: scripts, sql graph, unsure, open transaction
@pytest.mark.parametrize(
    "first, left_open",
    [
        ("BEGIN", True),
        ("/* a */ start transaction", True),
        ("BEGIN; SAVEPOINT a; ROLLBACK TO a", True),
        ("BEGIN; COMMIT AND CHAIN", True),
        ("BEGIN; COMMIT", False),
        ("BEGIN; ROLLBACK", False),
        ("BEGIN; END; SELECT 'BEGIN'", False),
    ],
)
def test_a_transaction_left_open_gives_no_graph(monkeypatch, first, left_open):
    _fake_script(monkeypatch)
    r = _graph(f"{first}; SELECT id FROM orders")
    assert isinstance(r, Err) and "transaction open" in r.message if left_open else r == _ORDERS_PLAN
