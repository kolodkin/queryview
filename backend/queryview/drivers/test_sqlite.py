"""SQLite-specific behavior against a real temp file: required path, read-only
opens, declared types and its guards. Shared file-driver behavior is in
test_file_drivers; registry conformance and config round-trip in test_contract."""

from __future__ import annotations

import asyncio
import sqlite3
import threading

import pytest

from queryview.drivers import sqlite
from queryview.drivers.base import Err, FieldsResult, RowsResult, TablesResult, query_timeout
from queryview.drivers.sqlite import SqliteConfig, SqliteDriver


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "qv.sqlite"
    con = sqlite3.connect(str(path))
    con.execute("CREATE TABLE items (id INTEGER, name TEXT)")
    con.execute("INSERT INTO items VALUES (1,'alpha'),(2,'beta'),(3,'gamma')")
    con.commit()
    con.close()
    return str(path)


def test_parse_config_requires_a_path():
    d = SqliteDriver()
    assert d.parse_config({"path": " "}) == (None, "path required")
    assert d.parse_config({"path": ":memory:"})[0] is None
    assert d.parse_config({"path": " /tmp/x.sqlite "})[0] == SqliteConfig("/tmp/x.sqlite")


def test_test_reports_a_missing_file(tmp_path, db_path):
    d = SqliteDriver()
    assert _run(d.test(SqliteConfig(db_path)))["ok"] is True
    r = _run(d.test(SqliteConfig(str(tmp_path / "missing.sqlite"))))
    assert r["ok"] is False and "unable to open" in r["message"]
    assert not (tmp_path / "missing.sqlite").exists()  # a read-only open never creates


# req: explorer, tables, estimates, drivers, sqlite
def test_list_tables_names_tables_and_views_without_estimates(db_path):
    sqlite3.connect(db_path).execute("CREATE VIEW v AS SELECT id FROM items").close()
    r = _run(SqliteDriver().list_tables(SqliteConfig(db_path), None))
    assert r == TablesResult(
        [{"name": "items", "rows": None, "bytes": None}, {"name": "v", "rows": None, "bytes": None}]
    )


# req: query, agent, read only
def test_run_sql_is_read_only_and_capped(db_path):
    d = SqliteDriver()
    r = _run(d.run_sql(SqliteConfig(db_path), "SELECT id FROM items ORDER BY id", None, 2))
    assert isinstance(r, RowsResult) and r.rows.data == [[1], [2]]
    r = _run(d.run_sql(SqliteConfig(db_path), "DELETE FROM items", None, 10))
    assert isinstance(r, Err) and "readonly" in r.message
    assert sqlite3.connect(db_path).execute("SELECT count(*) FROM items").fetchone() == (3,)


def test_test_rejects_a_file_that_is_not_sqlite(tmp_path):
    junk = tmp_path / "notes.txt"
    junk.write_text("not a database")
    r = _run(SqliteDriver().test(SqliteConfig(str(junk))))
    assert r["ok"] is False and "not a database" in r["message"]


def test_path_with_uri_characters_opens_that_file(tmp_path):
    path = tmp_path / "report%41 #1?.sqlite"
    sqlite3.connect(str(path)).execute("CREATE TABLE sqlitemetrics (x)").close()
    r = _run(SqliteDriver().list_tables(SqliteConfig(str(path)), None))
    assert r == TablesResult([{"name": "sqlitemetrics", "rows": None, "bytes": None}])


def test_run_sql_refuses_attach_and_vacuum_into(tmp_path, db_path):
    d = SqliteDriver()
    for sql in (f"ATTACH '{tmp_path}/new.db' AS n", f"VACUUM INTO '{tmp_path}/copy.db'"):
        assert isinstance(_run(d.run_sql(SqliteConfig(db_path), sql, None, 10)), Err)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["qv.sqlite"]


# req: connect, files, attach, vacuum
def test_execute_script_refuses_attach_on_a_file_inside_the_agent_paths(tmp_path, db_path, monkeypatch):
    script = f"ATTACH '{tmp_path}/new.db' AS n"
    monkeypatch.setenv("AGENT_FILE_PATHS", str(tmp_path / "elsewhere"))
    assert _run(SqliteDriver().execute_script(SqliteConfig(db_path), script, None))[0].ok
    monkeypatch.setenv("AGENT_FILE_PATHS", str(tmp_path))
    for sql in (f"ATTACH '{tmp_path}/other.db' AS o", f"VACUUM INTO '{tmp_path}/copy.db'"):
        assert _run(SqliteDriver().execute_script(SqliteConfig(db_path), sql, None))[0].ok is False
    assert sorted(p.name for p in tmp_path.iterdir()) == ["new.db", "qv.sqlite"]


def test_execute_script_does_not_create_a_missing_file(tmp_path):
    results = _run(SqliteDriver().execute_script(SqliteConfig(str(tmp_path / "typo.sqlite")), "SELECT 1", None))
    assert results[0].ok is False and not (tmp_path / "typo.sqlite").exists()


def test_a_failed_open_waits_for_its_worker_thread(tmp_path, monkeypatch):
    # aiosqlite stops its thread without waiting on a failed open; unwaited, it
    # can answer a loop asyncio.run has already closed, and die with an error.
    errors = []
    monkeypatch.setattr(threading, "excepthook", errors.append)
    for _ in range(20):
        _run(SqliteDriver().execute_script(SqliteConfig(str(tmp_path / "typo.sqlite")), "SELECT 1", None))
    for t in threading.enumerate():
        if "_connection_worker_thread" in t.name:
            t.join(5)
    assert errors == []


# req: query, timeout, applies, drivers
def test_a_query_past_the_timeout_is_aborted(monkeypatch, db_path):
    monkeypatch.setattr(sqlite, "RUN_SQL_TIMEOUT_SECONDS", 0)
    endless = "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM n) SELECT count(*) FROM n"
    r = _run(SqliteDriver().run_sql(SqliteConfig(db_path), endless, None, 10))
    assert isinstance(r, Err) and "interrupted" in r.message
    # The query page's limit is the session's query timeout.
    token = query_timeout.set(0)
    try:
        r = _run(SqliteDriver().run_query(SqliteConfig(db_path), endless, None, 10, 0, None))
    finally:
        query_timeout.reset(token)
    assert isinstance(r, Err) and "interrupted" in r.message


def test_declared_types_name_columns_even_without_rows(db_path):
    con = sqlite3.connect(db_path)
    con.execute("CREATE TABLE prices (id INTEGER, amount NUMERIC, at DATETIME)")
    con.execute("INSERT INTO prices VALUES ('not-an-int', NULL, NULL)")  # values needn't match the declaration
    con.commit()
    con.close()
    d = SqliteDriver()
    sql = "SELECT p.id, p.amount, p.at, i.id, i.id + 1 AS next FROM prices p JOIN items i ON 1"
    r = _run(d.describe_query(SqliteConfig(db_path), sql + " WHERE 0", None))
    assert isinstance(r, FieldsResult)
    assert [f["type"] for f in r.fields] == ["INTEGER", "NUMERIC", "DATETIME", "INTEGER", ""]
    r = _run(d.run_query(SqliteConfig(db_path), sql, None, 1, 0, None))
    assert isinstance(r, RowsResult)
    assert [c.type for c in r.rows.meta] == [
        "INTEGER",
        "NUMERIC",
        "DATETIME",
        "INTEGER",
        "INTEGER",
    ]  # expression: value class


def test_a_table_named_like_the_type_view_still_reads(db_path):
    con = sqlite3.connect(db_path)
    con.execute("CREATE TABLE _qv_types (id INTEGER)")
    con.execute("INSERT INTO _qv_types VALUES (5)")
    con.commit()
    con.close()
    r = _run(SqliteDriver().run_query(SqliteConfig(db_path), "SELECT * FROM _qv_types", None, 10, 0, None))
    assert isinstance(r, RowsResult) and r.rows.data == [[5]] and r.rows.meta[0].type == "INTEGER"


def test_a_path_with_a_doubled_leading_slash_opens(db_path):
    r = _run(SqliteDriver().test(SqliteConfig("/" + db_path)))
    assert r["ok"] is True, r


@pytest.fixture
def graph_path(tmp_path, monkeypatch):
    """Authors, books with a composite text key, an unkeyed and an unlinked table."""
    monkeypatch.setattr("queryview.drivers.rowgraph.catalogs", {})
    path = tmp_path / "graph.sqlite"
    con = sqlite3.connect(str(path))
    con.executescript(
        """
        CREATE TABLE authors (id INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE books (code VARCHAR(10), ed INT, title TEXT, author_id INTEGER REFERENCES Authors,
                            PRIMARY KEY (code, ed));
        CREATE TABLE notes (body TEXT, author_id INTEGER REFERENCES authors(id));
        CREATE TABLE tags (id INTEGER PRIMARY KEY);
        CREATE TABLE blobs (k BLOB PRIMARY KEY, author_id INTEGER REFERENCES authors(id));
        INSERT INTO authors VALUES (1, 'Ada'), (2, 'Ben');
        INSERT INTO books VALUES ('it''s', 1, 'Tides', 1), ('salt', 2, 'Salt', 1), ('none', 1, 'Orphan', NULL);
        """
    )
    con.close()
    return SqliteConfig(str(path))


# req: explorer, row graph, key, listed
def test_sqlite_list_tables_reports_keys_a_foreign_key_links(graph_path):
    r = _run(SqliteDriver().list_tables(graph_path, None))
    assert isinstance(r, TablesResult)
    keys = {t["name"]: t.get("key") for t in r.tables}
    # A key of no usable type (blobs) or that no foreign key links (tags) is none.
    assert keys == {"authors": ["id"], "books": ["code", "ed"], "notes": None, "tags": None, "blobs": None}


# req: explorer, row graph, key, virtual
def test_sqlite_lists_a_file_whose_virtual_table_module_is_missing(graph_path):
    # A module this Python's sqlite3 lacks (sqlite-vec, spellfix1) fails any pragma on its table.
    con = sqlite3.connect(graph_path.path)
    con.execute("PRAGMA writable_schema = ON")
    con.execute(
        "INSERT INTO sqlite_master VALUES ('table', 'vec', 'vec', 0, 'CREATE VIRTUAL TABLE vec USING nosuchmod()')"
    )
    con.commit()
    con.close()
    r = _run(SqliteDriver().list_tables(graph_path, None))
    assert isinstance(r, TablesResult)
    assert {t["name"]: t.get("key") for t in r.tables}["authors"] == ["id"]


# req: explorer, row graph, around, shape
# req: explorer, row graph, around, node
# req: explorer, row graph, around, relationship
def test_sqlite_around_returns_the_row_and_its_linked_rows_in_column_order(graph_path):
    r = _run(SqliteDriver().around(graph_path, None, '["authors","1"]', 300))
    assert isinstance(r, RowsResult)
    n, rel, m = r.rows.data[0]
    assert n["properties"] == {"id": 1, "name": "Ada"}
    # SQLite keeps no constraint names: the key is named as Postgres would by default.
    assert rel["type"] == "books_author_id_fkey"
    assert rel["start"] == '["books","it\'s","1"]' and rel["end"] == n["id"]
    assert list(m["properties"]) == ["code", "ed", "title", "author_id"]
    assert len(r.rows.data) == 2


# req: explorer, row graph, around, node id
def test_sqlite_around_names_the_row_by_the_key_it_holds(graph_path):
    r = _run(SqliteDriver().around(graph_path, None, '["authors","01"]', 300))
    assert isinstance(r, RowsResult)
    assert r.rows.data[0][0]["id"] == r.rows.data[0][1]["end"] == '["authors","1"]'


# req: explorer, row graph, around, composite
# req: explorer, row graph, around, alone
def test_sqlite_around_follows_a_composite_key_to_its_parent(graph_path):
    r = _run(SqliteDriver().around(graph_path, None, '["books","it\'s","1"]', 300))
    assert isinstance(r, RowsResult)
    [[n, rel, m]] = r.rows.data
    assert n["properties"]["title"] == "Tides" and m["id"] == '["authors","1"]'
    alone = _run(SqliteDriver().around(graph_path, None, '["books","none","1"]', 300))
    assert isinstance(alone, RowsResult)
    assert alone.rows.data == [
        [
            {
                "id": '["books","none","1"]',
                "labels": ["books"],
                "properties": {"code": "none", "ed": 1, "title": "Orphan", "author_id": None},
            },
            None,
            None,
        ]
    ]


# req: explorer, row graph, around, refused
def test_sqlite_around_rejects_bad_ids_and_missing_rows(graph_path):
    d = SqliteDriver()
    assert _run(d.around(graph_path, None, "nope", 300)) == Err("invalid node id")
    assert _run(d.around(graph_path, None, '["notes","x"]', 300)) == Err("no such table or key")
    assert _run(d.around(graph_path, None, '["authors","9"]', 300)) == Err("row not found")
    one = _run(d.around(graph_path, None, '["authors","1"]', 1))
    assert isinstance(one, RowsResult) and len(one.rows.data) == 1


# req: explorer, row graph, linked, page
# req: explorer, row graph, linked, refused
def test_sqlite_linked_names_the_page_rows_with_linked_rows(graph_path):
    d = SqliteDriver()
    assert _run(d.linked(graph_path, None, ['["authors","1"]', '["authors","2"]'])) == ['["authors","1"]']
    books = ['["books","it\'s","1"]', '["books","none","1"]', '["books","salt","2"]']
    marked = _run(d.linked(graph_path, None, books))
    assert isinstance(marked, list) and sorted(marked) == [books[0], books[2]]
    assert _run(d.linked(graph_path, None, ['["authors","1"]', '["books","x","1"]'])) == Err("invalid node id")


# req: explorer, row graph, catalog
def test_sqlite_reads_the_catalog_once_until_the_table_list_reloads(graph_path):
    d = SqliteDriver()
    _run(d.around(graph_path, None, '["authors","1"]', 300))
    con = sqlite3.connect(graph_path.path)
    con.execute("CREATE TABLE reviews (id INTEGER PRIMARY KEY, author_id INTEGER REFERENCES authors(id))")
    con.execute("INSERT INTO reviews VALUES (5, 2)")
    con.commit()
    con.close()
    assert _run(d.linked(graph_path, None, ['["authors","2"]'])) == []  # the kept keys
    _run(d.list_tables(graph_path, None))
    assert _run(d.linked(graph_path, None, ['["authors","2"]'])) == ['["authors","2"]']


# req: explorer, row graph, linked, page
def test_sqlite_linked_checks_a_full_page_of_a_widely_referenced_table(tmp_path, monkeypatch):
    # 1000 ids and 40 referencing tables: binding the page per end would pass SQLite's 32766 variables.
    monkeypatch.setattr("queryview.drivers.rowgraph.catalogs", {})
    path = tmp_path / "hub.sqlite"
    con = sqlite3.connect(str(path))
    con.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")
    con.executemany("INSERT INTO users VALUES (?)", [(i,) for i in range(1000)])
    for n in range(40):
        con.execute(f"CREATE TABLE t{n} (id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users(id))")
    con.execute("INSERT INTO t39 VALUES (1, 7)")
    con.commit()
    con.close()
    ids = [f'["users","{i}"]' for i in range(1000)]
    assert _run(SqliteDriver().linked(SqliteConfig(str(path)), None, ids)) == ['["users","7"]']
