"""Postgres-specific behavior: run_query builds double-quoted, `_qv`-aliased
paginated SQL (asyncpg is monkeypatched — no server). Registry conformance,
config round-trip, and validation are covered by test_driver_contract; live
connect/query/describe by e2e."""

from __future__ import annotations

import asyncio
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
    close_idle_connections,
    query_timeout,
)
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

        async def reset(self):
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


def test_list_tables_queries_public_schema_with_estimates(monkeypatch):
    d = PostgresDriver()
    captured = {}

    class _Conn:
        async def fetch(self, sql):
            captured["sql"] = sql
            return [
                {"name": "items", "rows": 3, "bytes": 16384, "view": False},
                {"name": "fresh", "rows": None, "bytes": 8192, "view": False},  # never analyzed
                {"name": "v_items", "rows": None, "bytes": 0, "view": True},
            ]

        async def close(self):
            pass

        async def reset(self):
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


def test_a_named_database_is_the_only_one_tested_and_listed(monkeypatch):
    attempts = []

    class FakeConn:
        async def fetchval(self, sql):
            return 1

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


def _reuse_fake(monkeypatch, hang=None):
    """Fake connections that count connects, resets and drops; a query whose
    text contains `hang` never answers."""
    log = SimpleNamespace(connects=0, resets=0, dropped=0, closed=0)

    class _Stmt:
        def __init__(self, sql):
            self.sql = sql

        def get_attributes(self):
            return ()

        async def fetch(self):
            if hang and hang in self.sql:
                await asyncio.Event().wait()
            return []

        def get_statusmsg(self):
            return "OK"

    class _Txn:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    class _Conn:
        def transaction(self, readonly=False):
            return _Txn()

        async def prepare(self, sql):
            return _Stmt(sql)

        async def reset(self):
            log.resets += 1

        def terminate(self):
            log.dropped += 1

        async def close(self):
            log.closed += 1

    async def fake_connect(c, database, command_timeout=None):
        log.connects += 1
        return _Conn()

    monkeypatch.setattr("queryview.drivers.postgres._raw_connect", fake_connect)
    return log


CFG = PgConfig("h", 5432, "u", "")


# req: architecture/overview/connection-reuse
def test_reads_share_a_connection_and_a_cut_off_one_is_dropped(monkeypatch):
    d = PostgresDriver()
    log = _reuse_fake(monkeypatch, hang="slow")

    async def requests():
        await d.run_query(CFG, "SELECT 1", "sales", 10, 0, None)
        await d.describe_query(CFG, "SELECT 1", "sales")
        assert (log.connects, log.resets) == (1, 2)  # one connection, reset after each read
        await d.run_query(CFG, "SELECT 1", "other", 10, 0, None)
        assert log.connects == 2  # another database, another connection
        task = asyncio.ensure_future(d.run_query(CFG, "SELECT slow", "sales", 10, 0, None))
        await asyncio.sleep(0)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        assert log.dropped == 1  # cut off mid-read: never handed to the next one
        await d.run_query(CFG, "SELECT 1", "sales", 10, 0, None)
        assert log.connects == 3
        await d.execute_script(CFG, "SELECT 1", "sales")
        assert (log.connects, log.closed) == (4, 1)  # a script connects alone
        close_idle_connections()
        assert log.dropped == 3  # the two idle ones

    asyncio.run(requests())
