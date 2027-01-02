"""MySQL-specific behavior against a fake aiomysql connection (no server):
backtick-quoted `_qv` pagination, the table list, scripts and read-only
run_sql. Registry conformance and config validation are in test_contract."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from pymysql.constants import COMMAND, FIELD_TYPE
from pymysql.err import OperationalError

from queryview.drivers.base import (
    RUN_SQL_TIMEOUT_SECONDS,
    SCRIPT_ROW_CAP,
    SCRIPT_TIMEOUT_SECONDS,
    Column,
    DatabasesResult,
    Err,
    RowsResult,
    TablesResult,
    TextResult,
)
from queryview.drivers.held import connections, owner
from queryview.drivers.mysql import _CONV, MySqlConfig, MySqlDriver, _MyHeld, _raw_connect

CFG = MySqlConfig("h", 3306, "u", "")


def _fake(monkeypatch, results):
    """A fake connection: each executed SQL is recorded; `results(sql)` gives
    (description, rows) for a SELECT, None for a command, or raises."""
    log = {"sql": [], "drained": 0}

    class _Cursor:
        async def execute(self, sql):
            log["sql"].append(sql)
            out = results(sql)
            self.description, self._rows = out if out else (None, [])
            self.rowcount = -1 if out else 2

        async def fetchall(self):
            return self._rows

        async def fetchmany(self, n):
            log["fetchmany"] = n
            return self._rows[:n]

        async def close(self):
            log["drained"] += 1
            if "close_error" in log:
                raise log["close_error"]

    class _Conn:
        closed, _reader = False, SimpleNamespace(at_eof=lambda: False)

        def thread_id(self):
            return 7

        def get_transaction_status(self):
            return log.get("in_transaction", False)

        async def cursor(self, cls):
            log.setdefault("cursors", []).append(cls.__name__)
            return _Cursor()

        def close(self):
            log["closed"] = True

    async def fake_connect(c, database, timeout=None):
        log["database"] = database
        log.setdefault("timeouts", []).append(timeout)
        return _Conn()

    monkeypatch.setattr("queryview.drivers.mysql._raw_connect", fake_connect)
    return log


ID = (("id", FIELD_TYPE.LONGLONG),)


def test_run_query_builds_aliased_backtick_sql_and_decodes_json(monkeypatch):
    desc = (("id", FIELD_TYPE.LONGLONG), ("doc", FIELD_TYPE.JSON))
    log = _fake(monkeypatch, lambda sql: (desc, [(2**60, '{"a": 1.5}')]))
    r = asyncio.run(MySqlDriver().run_query(CFG, "SELECT * FROM t;", "shop", 50, 10, [{"name": "a b", "dir": "desc"}]))
    assert isinstance(r, RowsResult)
    assert r.rows.meta == [Column("id", "bigint"), Column("doc", "json")]
    assert r.rows.data == [[str(2**60), {"a": "1.5"}]]
    assert log["database"] == "shop" and log.get("closed")
    assert log["cursors"][-1] == "Cursor"  # a LIMIT-bounded page is buffered
    assert log["sql"] == [
        "SET SESSION TRANSACTION READ ONLY",  # a SELECT calling a function that writes is refused
        "SELECT * FROM (\nSELECT * FROM t\n) AS _qv ORDER BY `a b` DESC LIMIT 50 OFFSET 10",
    ]

    csv = asyncio.run(MySqlDriver().export_csv(CFG, "SELECT 1", "shop", 50, 0, None))
    assert isinstance(csv, TextResult) and csv.text == 'id,doc\n1152921504606846976,"{""a"": 1.5}"'


# req: explorer, tables, estimates, drivers, mysql
def test_list_tables_reads_information_schema(monkeypatch):
    monkeypatch.setattr("queryview.drivers.rowgraph.catalogs", {})
    tables = [("items", 3, 16384, 0), ("v", None, None, 1)]
    log = _fake(monkeypatch, lambda sql: (ID, tables if "TABLES" in sql else []))
    r = asyncio.run(MySqlDriver().list_tables(CFG, "shop"))
    assert isinstance(r, TablesResult)
    assert r.tables == [
        {"name": "items", "rows": 3, "bytes": 16384, "view": False},
        {"name": "v", "rows": None, "bytes": None, "view": True},
    ]
    assert "TABLE_SCHEMA = DATABASE()" in log["sql"][0]


def test_run_sql_is_read_only_and_capped(monkeypatch):
    log = _fake(monkeypatch, lambda sql: None if sql.startswith("SET") else (ID, [(1,), (2,), (3,)]))
    r = asyncio.run(MySqlDriver().run_sql(CFG, "SHOW TABLES", "shop", 2))
    assert isinstance(r, RowsResult) and r.rows.data == [[1], [2]]
    assert log["sql"] == ["SET SESSION TRANSACTION READ ONLY", "SHOW TABLES"]


# req: scripts, mysql, cap, killed
# req: scripts, errors, stop, drivers
# req: scripts, rows, cap, drivers
def test_execute_script_kills_a_capped_select_and_stops_at_the_first_error(monkeypatch):
    def results(sql):
        if "missing" in sql:
            raise RuntimeError("Table 'shop.missing' doesn't exist")
        if sql == "SELECT 'x'":
            return (ID, [("x",)])
        return (ID, [(i,) for i in range(SCRIPT_ROW_CAP + 5)]) if sql.startswith("SELECT") else None

    log = _fake(monkeypatch, results)
    out = asyncio.run(
        MySqlDriver().execute_script(
            CFG, "INSERT INTO t VALUES (1),(2); SELECT id FROM t; SELECT 'x'; SELECT * FROM missing; SELECT 1", "shop"
        )
    )
    assert [(r.ok, r.status) for r in out] == [(True, "OK, 2 rows affected"), (True, ""), (True, ""), (False, "")]
    rows = out[1].rows
    assert out[1].truncated and rows is not None and len(rows.data) == SCRIPT_ROW_CAP
    assert log["fetchmany"] == SCRIPT_ROW_CAP + 1 and log["drained"] == 2
    assert log["cursors"].count("Cursor") == 1  # only the KILL; the capped statements are unbuffered
    # Only the capped SELECT is killed, from a second connection, before its rest is read.
    assert log["sql"][:4] == ["INSERT INTO t VALUES (1),(2)", "SELECT id FROM t", "KILL QUERY 7", "SELECT 'x'"]
    assert "missing" in out[3].message and len(log["sql"]) == 5


# req: scripts, mysql, cap, killed
def test_a_killed_select_is_not_an_error(monkeypatch):
    log = _fake(monkeypatch, lambda sql: (ID, [(1,)] * (SCRIPT_ROW_CAP + 1)))
    log["close_error"] = OperationalError(1317, "Query execution was interrupted")
    out = asyncio.run(MySqlDriver().execute_script(CFG, "SELECT id FROM t; SELECT id FROM t", "shop"))
    assert [r.ok for r in out] == [True, True]
    # Any other error while reading the rest stands.
    log["close_error"] = OperationalError(2013, "Lost connection to MySQL server during query")
    out = asyncio.run(MySqlDriver().execute_script(CFG, "SELECT id FROM t", "shop"))
    assert not out[0].ok and "Lost connection" in out[0].message


# req: scripts, mysql, cap, transaction
def test_a_capped_select_in_a_transaction_is_read_to_its_end(monkeypatch):
    # A `FOR UPDATE` in the script's transaction locks only the rows it reaches.
    log = _fake(monkeypatch, lambda sql: (ID, [(1,)] * (SCRIPT_ROW_CAP + 1)))
    log["in_transaction"] = True
    out = asyncio.run(MySqlDriver().execute_script(CFG, "SELECT id FROM t FOR UPDATE", "shop"))
    assert out[0].truncated and log["sql"] == ["SELECT id FROM t FOR UPDATE"] and log["drained"] == 1


# req: scripts, mysql, cap, no kill
def test_a_failed_kill_falls_back_to_reading_the_rest(monkeypatch):
    def results(sql):
        if sql.startswith("KILL"):
            raise OperationalError(1040, "Too many connections")
        return (ID, [(1,)] * (SCRIPT_ROW_CAP + 1))

    log = _fake(monkeypatch, results)
    out = asyncio.run(MySqlDriver().execute_script(CFG, "SELECT id FROM t", "shop"))
    assert out[0].ok and out[0].truncated and log["drained"] == 1


# req: scripts, mysql, cap, call
def test_a_capped_call_is_read_to_its_end(monkeypatch):
    # Only a read is killed: a procedure may still write after its first result.
    log = _fake(monkeypatch, lambda sql: (ID, [(1,)] * (SCRIPT_ROW_CAP + 1)))
    out = asyncio.run(MySqlDriver().execute_script(CFG, "call refresh_report()", "shop"))
    assert out[0].truncated and log["sql"] == ["call refresh_report()"] and log["drained"] == 1


def test_scripts_skip_hash_comments(monkeypatch):
    log = _fake(monkeypatch, lambda sql: (ID, [(1,)]))
    asyncio.run(MySqlDriver().execute_script(CFG, "# don't split here; nor here\nSELECT 1; SELECT 2", "shop"))
    assert log["sql"] == ["# don't split here; nor here\nSELECT 1", "SELECT 2"]


def test_run_sql_refuses_file_writes_before_connecting(monkeypatch):
    log = _fake(monkeypatch, lambda sql: (ID, [(1,)]))
    for sql in (
        "SELECT * FROM t INTO OUTFILE '/tmp/t.csv'",
        "select 1 into /* x */ dumpfile '/tmp/t.bin'",
        "SELECT 1 /*! INTO OUTFILE '/tmp/t.csv' */",
        "SELECT 1 /*!50000INTO OUTFILE '/tmp/t.csv'*/",
    ):
        r = asyncio.run(MySqlDriver().run_sql(CFG, sql, "shop", 10))
        assert isinstance(r, Err) and "INTO OUTFILE" in r.message
    assert "sql" not in log or log["sql"] == []
    # Quoted or commented out, the words are not code.
    for sql in ("SELECT 'into outfile'", "SELECT 1 # INTO OUTFILE '/tmp/t'", "SELECT 1 AS `into dumpfile`"):
        assert isinstance(asyncio.run(MySqlDriver().run_sql(CFG, sql, "shop", 10)), RowsResult)


def test_each_connection_gets_its_timeout_server_side(monkeypatch):
    log = _fake(monkeypatch, lambda sql: None if sql.startswith("SET") else (ID, [(1,)]))
    asyncio.run(MySqlDriver().run_sql(CFG, "SELECT 1", "shop", 10))
    asyncio.run(MySqlDriver().execute_script(CFG, "SELECT 1", "shop"))
    asyncio.run(MySqlDriver().run_query(CFG, "SELECT 1", "shop", 10, 0, None))
    assert log["timeouts"] == [RUN_SQL_TIMEOUT_SECONDS, SCRIPT_TIMEOUT_SECONDS, None]


def test_errors_become_err(monkeypatch):
    async def boom(c, database):
        raise OSError("Can't connect to MySQL server")

    monkeypatch.setattr("queryview.drivers.mysql._raw_connect", boom)
    assert isinstance(asyncio.run(MySqlDriver().list_databases(CFG)), Err)
    assert asyncio.run(MySqlDriver().test(CFG))["ok"] is False
    assert not asyncio.run(MySqlDriver().execute_script(CFG, "SELECT 1", "shop"))[0].ok


def test_connections_turn_multi_statements_off(monkeypatch):
    # aiomysql always negotiates multi-statements; without this a single run_sql
    # call could switch its session back to READ WRITE and then write.
    sent = []

    class _Conn:
        async def _execute_command(self, command, arg):
            sent.append((command, arg))

        async def _read_packet(self):
            pass

        async def query(self, sql):
            sent.append(sql)

    async def fake_connect(**kwargs):
        return _Conn()

    monkeypatch.setattr("queryview.drivers.mysql.aiomysql.connect", fake_connect)
    asyncio.run(_raw_connect(CFG, "shop", 60))
    assert sent[0] == (COMMAND.COM_SET_OPTION, b"\x01\x00")  # MYSQL_OPTION_MULTI_STATEMENTS_OFF
    # The server ends a SELECT at the same timeout the client gives up at.
    assert sent[1:] == ["SET SESSION max_execution_time = 60000"]


def test_duplicate_column_names_run_unwrapped(monkeypatch):
    # A derived table needs unique names: `a.id, b.id` falls back to the SQL as
    # written, skipping the rows before the page.
    def results(sql):
        if "_qv" in sql:
            raise OperationalError(1060, "Duplicate column name 'id'")
        return ((("id", FIELD_TYPE.LONG), ("id", FIELD_TYPE.LONG)), [(1, 10), (2, 20), (3, 30)])

    log = _fake(monkeypatch, results)
    r = asyncio.run(MySqlDriver().run_query(CFG, "SELECT a.id, b.id FROM a JOIN b;", "shop", 1, 1, None))
    assert isinstance(r, RowsResult) and r.rows.data == [[2, 20]]
    assert log["sql"][2] == "SELECT a.id, b.id FROM a JOIN b" and log["fetchmany"] == 2
    # A column sort needs the wrapper, so the error stands.
    assert isinstance(asyncio.run(MySqlDriver().run_query(CFG, "SELECT 1", "shop", 1, 0, [{"name": "id"}])), Err)


def test_time_and_bit_keep_their_values():
    assert _CONV[FIELD_TYPE.TIME]("25:00:00") == "25:00:00"  # not a timedelta's "1 day, 1:00:00"
    assert _CONV[FIELD_TYPE.BIT](b"\x05") == 5


# req: connect, add, named database, only
def test_a_named_database_is_the_only_one_tested_and_listed(monkeypatch):
    log = _fake(monkeypatch, lambda sql: (ID, [(1,)]))
    cfg = MySqlConfig("h", 3306, "u", "", "sales_reporting")
    assert asyncio.run(MySqlDriver().test(cfg))["ok"] is True
    assert log["database"] == "sales_reporting"
    r = asyncio.run(MySqlDriver().list_databases(cfg))
    assert r == DatabasesResult(["sales_reporting"], current="sales_reporting")
    assert log["sql"] == ["SELECT 1", "SELECT 1"]  # the test, then the listing's own check: no SHOW DATABASES


def test_a_saved_config_with_a_dropped_key_still_loads():
    data = {"host": "h", "port": 3306, "username": "u", "password": "", "show_all_databases": True}
    assert MySqlDriver().config_from_dict(data) == MySqlConfig("h", 3306, "u", "")


_PKS = [
    ("authors", "id", "int", "int"),
    ("books", "id", "bigint", "bigint unsigned"),
    ("events", "at", "datetime", "datetime"),
    ("tags", "id", "int", "int"),  # no foreign key touches it
]
_FKS = [
    ("books_author", "books", "author_id", "authors", "id"),
    ("events_book", "events", "book_id", "books", "id"),
]
_AUTHOR = (("id", FIELD_TYPE.LONG), ("name", FIELD_TYPE.VAR_STRING))
_BOOK = (("_qv_k0", FIELD_TYPE.VAR_STRING), ("id", FIELD_TYPE.LONGLONG), ("author_id", FIELD_TYPE.LONG))


def _graph(monkeypatch, row=((1, "Ada"),), books=(("18446744073709551615", 18446744073709551615, 1),)):
    """A fake over the catalog above; `row` is what the picked row's SELECT returns."""
    monkeypatch.setattr("queryview.drivers.rowgraph.catalogs", {})

    def results(sql):
        if "CONSTRAINT_NAME = 'PRIMARY'" in sql:
            return (("t",), ("c",), ("d",), ("ct",)), _PKS
        if "REFERENCED_TABLE_NAME" in sql:
            return (("n",), ("t",), ("c",), ("rt",), ("rc",)), _FKS
        if "information_schema.TABLES" in sql:
            return (("n",), ("r",), ("b",), ("v",)), [(t, 1, 1, 0) for t in ("authors", "books", "events", "tags")]
        if sql.startswith("SELECT t.*"):
            return _AUTHOR, list(row)
        if "JOIN `books`" in sql:
            return _BOOK, list(books)
        if "EXISTS" in sql:
            return (("k",),), [("1",)]
        return None

    return _fake(monkeypatch, results)


# req: explorer, row graph, key, listed
def test_mysql_list_tables_reports_keys_a_foreign_key_links(monkeypatch):
    _graph(monkeypatch)
    r = asyncio.run(MySqlDriver().list_tables(CFG, "shop"))
    assert isinstance(r, TablesResult)
    tables = {t["name"]: t for t in r.tables}
    assert tables["authors"]["key"] == ["id"] and tables["books"]["key"] == ["id"]
    assert "key" not in tables["events"] and "key" not in tables["tags"]  # a datetime key; no link


# req: explorer, row graph, around, shape
# req: explorer, row graph, around, node
# req: explorer, row graph, around, relationship
# req: explorer, row graph, around, values
# req: explorer, row graph, around, quoted
def test_mysql_around_returns_the_row_and_its_linked_rows_in_column_order(monkeypatch):
    log = _graph(monkeypatch)
    r = asyncio.run(MySqlDriver().around(CFG, "shop", '["authors","1"]', 300))
    assert isinstance(r, RowsResult)
    n, rel, m = r.rows.data[0]
    assert n == {"id": '["authors","1"]', "labels": ["authors"], "properties": {"id": 1, "name": "Ada"}}
    assert (rel["type"], rel["start"], rel["end"]) == ("books_author", '["books","18446744073709551615"]', n["id"])
    assert m["properties"] == {"id": "18446744073709551615", "author_id": 1}  # beyond 2^53: text
    assert list(m["properties"]) == ["id", "author_id"]
    assert "SET SESSION TRANSACTION READ ONLY" in log["sql"]
    # Values go in as hex literals, never as written.
    assert all("'1'" not in s and "Ada" not in s for s in log["sql"])
    assert any("CAST(_utf8mb4 X'31' AS SIGNED)" in s for s in log["sql"])
    assert any(s.endswith("LIMIT 300") for s in log["sql"] if "JOIN `books`" in s)


# req: explorer, row graph, around, quoted
# req: explorer, row graph, around, refused
def test_mysql_around_quotes_identifiers_and_finds_no_missing_row(monkeypatch):
    log = _graph(monkeypatch, row=())
    r = asyncio.run(MySqlDriver().around(CFG, "shop", '["authors","9"]', 300))
    assert isinstance(r, Err) and r.message == "row not found"
    assert any("FROM `authors` t WHERE t.`id` =" in s for s in log["sql"])


# req: explorer, row graph, around, refused
@pytest.mark.parametrize("key", ["1abc", "Ada", "18446744073709551617"])
def test_mysql_around_finds_no_row_for_a_key_the_cast_would_bend(monkeypatch, key):
    _graph(monkeypatch)  # answers row 1 whatever is asked, as the cast of "1abc" does
    r = asyncio.run(MySqlDriver().around(CFG, "shop", f'["authors","{key}"]', 300))
    assert isinstance(r, Err) and r.message == "row not found"


# req: explorer, row graph, around, refused
def test_mysql_around_rejects_an_unusable_id_before_fetching(monkeypatch):
    for bad, message in (("nope", "invalid node id"), ('["events","x"]', "no such table or key")):
        log = _graph(monkeypatch)
        r = asyncio.run(MySqlDriver().around(CFG, "shop", bad, 300))
        assert isinstance(r, Err) and r.message == message
        assert not any(s.startswith("SELECT t.*") for s in log["sql"])


# req: explorer, row graph, linked, page
def test_mysql_linked_asks_once_for_the_page(monkeypatch):
    log = _graph(monkeypatch)
    r = asyncio.run(MySqlDriver().linked(CFG, "shop", ['["authors","1"]', '["authors","2"]']))
    assert r == ['["authors","1"]']
    (sql,) = [s for s in log["sql"] if "EXISTS" in s]
    assert "VALUES ROW(CAST(_utf8mb4 X'31' AS SIGNED)), ROW(CAST(_utf8mb4 X'32' AS SIGNED))" in sql


# req: explorer, row graph, catalog
def test_mysql_reads_the_catalog_once_until_the_table_list_reloads(monkeypatch):
    log = _graph(monkeypatch)
    d = MySqlDriver()
    asyncio.run(d.around(CFG, "shop", '["authors","1"]', 300))
    asyncio.run(d.linked(CFG, "shop", ['["authors","1"]']))
    assert sum("CONSTRAINT_NAME = 'PRIMARY'" in s for s in log["sql"]) == 1
    asyncio.run(d.list_tables(CFG, "shop"))
    assert sum("CONSTRAINT_NAME = 'PRIMARY'" in s for s in log["sql"]) == 2


# req: connect, held, reused
# req: connect, held, separate
def test_a_session_holds_one_connection_for_reads_and_another_for_scripts(monkeypatch):
    log = _fake(monkeypatch, lambda sql: None if sql.startswith("SET") else (ID, [(1,)]))
    resets = []

    async def reset(self, conn):
        resets.append(self.timeout)

    monkeypatch.setattr(_MyHeld, "reset", reset)

    async def go():
        owner.set("s1")
        for _ in range(2):
            await MySqlDriver().run_query(CFG, "SELECT 1", "shop", 10, 0, None)
            await MySqlDriver().execute_script(CFG, "SELECT 1", "shop")
            await asyncio.gather(*connections._tasks)  # the reset, then back to idle
        opened = list(log["timeouts"])
        await connections.close_all()
        return opened

    assert asyncio.run(go()) == [None, SCRIPT_TIMEOUT_SECONDS]  # two connects for four calls
    assert resets == [30, SCRIPT_TIMEOUT_SECONDS] * 2


# req: connect, held, reset
# req: connect, held, closed, reset
# req: connect, held, mysql, no database
def test_a_reset_restores_the_connection_and_refuses_one_with_an_unread_result():
    sent = []

    class _Conn:
        _result: SimpleNamespace | None = None

        async def _execute_command(self, command, payload):
            sent.append(command)

        async def _read_ok_packet(self):
            pass

        async def _read_packet(self):
            pass

        async def autocommit(self, on):
            sent.append(("autocommit", on))

        async def set_charset(self, name):
            sent.append(name)

        async def select_db(self, name):
            sent.append(name)

        async def query(self, sql):
            sent.append(sql)

    conn = _Conn()
    shop = _MyHeld(CFG, "shop", 30, write=True)
    asyncio.run(shop.reset(conn))
    assert sent == [
        0x1F,  # COM_RESET_CONNECTION: transaction, temporary tables, settings
        ("autocommit", True),
        "utf8mb4",  # the reset dropped it
        "shop",  # a script's USE may have left another
        COMMAND.COM_SET_OPTION,  # one statement a call, still
        "SET SESSION max_execution_time = 30000",
    ]
    conn._result = SimpleNamespace(unbuffered_active=True)
    with pytest.raises(RuntimeError):  # closed instead of drained
        asyncio.run(shop.reset(conn))
    with pytest.raises(RuntimeError):  # opened on no database: never held
        asyncio.run(_MyHeld(CFG, None, 30, write=True).reset(_Conn()))
