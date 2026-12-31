"""DuckDB-specific behavior against a real temp file: the :memory: default,
lazy runtime errors, and folder mode. Shared file-driver behavior is in
test_file_drivers; registry conformance and config round-trip in test_contract."""

from __future__ import annotations

import asyncio
import os
import threading
import time
from collections.abc import Coroutine
from typing import Any, TypeVar

import duckdb
import pytest

from queryview.drivers import duckdb as duckdb_mod
from queryview.drivers.base import Err, RowsResult, TablesResult
from queryview.drivers.duckdb import DuckConfig, DuckDBDriver

T = TypeVar("T")


def _run(coro):
    return asyncio.run(coro)


def _ok(coro: Coroutine[Any, Any, T | Err]) -> T:
    """Run a driver call that must succeed, narrowed to its result type."""
    r = asyncio.run(coro)
    assert not isinstance(r, Err), r
    return r


@pytest.fixture
def duck_path(tmp_path):
    path = tmp_path / "qv.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE items (id INTEGER, name TEXT)")
    con.execute("INSERT INTO items VALUES (1,'alpha'),(2,'beta'),(3,'gamma')")
    con.close()
    return str(path)


def test_parse_config_defaults_blank_path_to_memory():
    d = DuckDBDriver()
    assert d.parse_config({"path": ""})[0] == DuckConfig(":memory:")
    assert d.parse_config({"path": "/tmp/x.duckdb"})[0] == DuckConfig("/tmp/x.duckdb")


# req: explorer, tables, estimates, drivers, duckdb file
def test_list_tables_names_seeded_table_with_estimates(duck_path):
    d = DuckDBDriver()
    # rows is duckdb_tables()'s estimated_size; bytes is storage blocks × block
    # size (a small positive multiple of the 256KiB block for a tiny table).
    r = _run(d.list_tables(DuckConfig(duck_path), None))
    assert isinstance(r, TablesResult) and len(r.tables) == 1
    t = r.tables[0]
    assert t["name"] == "items" and t["rows"] == 3
    assert isinstance(t["bytes"], int) and t["bytes"] > 0


# req: scripts, rows, status, duckdb
def test_execute_script_reports_status_statements_without_rows(duck_path):
    # DuckDB 2 returns a bare Count/Success column for DML and SET; RETURNING
    # and a query that names its column Count still carry rows.
    d = DuckDBDriver()
    sql = (
        "SET threads = 1; UPDATE items SET id = id + 10; "
        "INSERT INTO items VALUES (4, 'delta') RETURNING id; SELECT count(*) AS Count FROM items"
    )
    results = _run(d.execute_script(DuckConfig(duck_path), sql, None))
    assert [(r.status, r.rows is None) for r in results[:2]] == [("OK", True), ("OK", True)]
    assert results[2].rows is not None and results[2].rows.data == [[4]]
    assert results[3].rows is not None and results[3].rows.data == [[4]]
    # The UPDATE ran once.
    assert duckdb.connect(duck_path).execute("SELECT sum(id) FROM items").fetchall() == [(40,)]


# req: scripts, errors, stop, lazy
def test_execute_script_reports_a_runtime_error_as_a_failed_statement(duck_path):
    # A relation binds lazily: the cast only fails when the rows are fetched.
    d = DuckDBDriver()
    results = _run(d.execute_script(DuckConfig(duck_path), "SELECT 1 AS a; SELECT 'abc'::INTEGER AS b; SELECT 2", None))
    assert [r.ok for r in results] == [True, False]
    assert "abc" in results[1].message


# req: scripts, files, duckdb, wait
def test_a_script_waits_for_a_query_on_the_same_file_instead_of_failing(duck_path):
    # DuckDB refuses a read-write open while a read-only one is open on the
    # same file; the Explorer listing tables while a script starts did just that.
    reader = duckdb_mod._open(duck_path, None)
    started = time.monotonic()
    threading.Timer(0.3, duckdb_mod._close, [reader]).start()
    results = _run(DuckDBDriver().execute_script(DuckConfig(duck_path), "SELECT 1", None))
    assert results[0].ok, results[0].message
    assert time.monotonic() - started >= 0.3


def test_file_connection_cannot_read_other_host_files(duck_path, tmp_path):
    # A file/memory connection has external access locked off, so unwrapped SQL
    # cannot read the host (e.g. QueryView's encryption.key) via read_text.
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP SECRET")
    d = DuckDBDriver()
    r = _run(d.run_sql(DuckConfig(duck_path), f"SELECT content FROM read_text('{secret}')", None, 10))
    assert isinstance(r, Err) and "Permission" in r.message
    # The connection still queries its own tables.
    assert isinstance(_run(d.run_sql(DuckConfig(duck_path), "SELECT count(*) FROM items", None, 10)), RowsResult)


def test_script_cannot_re_enable_external_access(duck_path, tmp_path):
    # run_script allows writes and multiple statements, but DuckDB refuses to
    # turn external access back on at runtime, so the read never runs.
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP SECRET")
    script = f"SET enable_external_access=true; SELECT content FROM read_text('{secret}')"
    results = _run(DuckDBDriver().execute_script(DuckConfig(duck_path), script, None))
    assert results[0].ok is False and "external access" in results[0].message
    # Stopped at the first error: the read_text statement never ran.
    assert not any("TOP SECRET" in str(r.rows) for r in results if r.rows is not None)


# --- folder mode -------------------------------------------------------------


@pytest.fixture
def folder(tmp_path):
    """A root with data files, a compressed file in a subfolder, a folder past
    a hidden folder and a symlink — the last two never listed."""
    import gzip

    (tmp_path / "items.csv").write_text("id,name\n1,alpha\n2,beta\n3,gamma\n")
    (tmp_path / "extra.csv").write_text("id,name\n4,delta\n")
    (tmp_path / "o'neil.csv").write_text("id,name\n5,epsilon\n")
    sub = tmp_path / "sub"
    sub.mkdir()
    with gzip.open(sub / "nested.csv.gz", "wt") as f:
        f.write("id,name\n1,alpha\n2,beta\n3,gamma\n")
    deep = sub / "deep1" / "deep2" / "deep3" / "deep4"
    deep.mkdir(parents=True)
    (deep / "x.csv").write_text("id\n1\n")
    hidden = tmp_path / ".hidden"
    hidden.mkdir()
    (hidden / "h.csv").write_text("id\n1\n")
    (tmp_path / "link").symlink_to(sub, target_is_directory=True)
    return str(tmp_path)


# req: explorer, folder, menu, one level
def test_list_databases_in_folder_mode_lists_one_level(folder):
    d = DuckDBDriver()
    r = _ok(d.list_databases(DuckConfig(folder)))
    assert r.root == folder and r.current == "." and r.truncated is False
    # Only the root's own subfolders; .hidden and the symlink are skipped.
    assert r.databases == [".", "sub"]
    # A deep current folder: its parent chain, itself, and its own subfolders.
    r = _ok(d.list_databases(DuckConfig(folder), current="sub/deep1"))
    assert r.current == "sub/deep1"
    assert r.databases == [".", "sub", "sub/deep1", "sub/deep1/deep2"]


# req: explorer, folder, reach, checked
def test_a_current_folder_that_is_gone_resolves_to_its_nearest_parent(folder):
    r = _ok(DuckDBDriver().list_databases(DuckConfig(folder), current="sub/deep1/missing/x"))
    assert r.current == "sub/deep1"


# req: explorer, folder, reach, checked
@pytest.mark.parametrize("bad", ["../x", "/etc", ".hidden", "link", "sub/../..", "sub//deep1", ""])
def test_a_current_folder_outside_the_rules_resolves_to_the_root(folder, bad):
    assert _ok(DuckDBDriver().list_databases(DuckConfig(folder), current=bad)).current == "."


def test_test_connection_succeeds_on_a_folder(folder):
    assert _run(DuckDBDriver().test(DuckConfig(folder)))["ok"] is True


# req: explorer, folder, files, reader
# req: explorer, folder, glob, named files
# req: explorer, tables, estimates, drivers, duckdb folder
def test_list_tables_in_folder_mode_lists_files_and_globs(folder):
    r = _ok(DuckDBDriver().list_tables(DuckConfig(folder), "."))
    names = [t["name"] for t in r.tables]
    assert names == ["extra.csv", "items.csv", "o'neil.csv", "*.csv"]
    items = next(t for t in r.tables if t["name"] == "items.csv")
    assert items["rows"] is None and items["bytes"] == os.path.getsize(os.path.join(folder, "items.csv"))
    assert items["query"] == "SELECT * FROM read_csv('items.csv')"
    glob = r.tables[-1]
    assert glob["path"] is None  # a glob has no single file to name
    assert glob["query"] == "SELECT * FROM read_csv(['extra.csv', 'items.csv', 'o''neil.csv'])"
    assert glob["bytes"] == sum(t["bytes"] for t in r.tables[:-1])
    quoted = next(t for t in r.tables if t["name"] == "o'neil.csv")
    assert quoted["query"] == "SELECT * FROM read_csv('o''neil.csv')"
    rows = _ok(DuckDBDriver().run_query(DuckConfig(folder), quoted["query"], ".", 10, 0, None))
    assert rows.rows.data == [[5, "epsilon"]]


# req: explorer, folder, union, globs only
def test_list_tables_union_flag_only_changes_globs(folder):
    r = _ok(DuckDBDriver().list_tables(DuckConfig(folder), ".", union=True))
    assert (
        r.tables[-1]["query"]
        == "SELECT * FROM read_csv(['extra.csv', 'items.csv', 'o''neil.csv'], union_by_name = true)"
    )
    assert r.tables[0]["query"] == "SELECT * FROM read_csv('extra.csv')"


# req: explorer, folder, files, reader
# req: explorer, folder, files, from root
def test_list_tables_recognizes_compressed_files_in_a_subfolder(folder):
    r = _ok(DuckDBDriver().list_tables(DuckConfig(folder), "sub"))
    assert [t["name"] for t in r.tables] == ["nested.csv.gz"]
    assert r.tables[0]["path"] == "sub/nested.csv.gz"  # shown and copied by the Explorer
    # Paths are from the root, so the same SQL works whichever folder is selected.
    assert r.tables[0]["query"] == "SELECT * FROM read_csv('sub/nested.csv.gz', compression = 'gzip')"


# req: explorer, folder, files, from root
def test_folder_queries_resolve_relative_to_the_root(folder):
    d = DuckDBDriver()
    cfg = DuckConfig(folder)
    r = _ok(d.run_query(cfg, "SELECT * FROM read_csv('items.csv')", ".", 10, 0, [{"name": "id", "dir": "ASC"}]))
    assert r.rows.data == [[1, "alpha"], [2, "beta"], [3, "gamma"]]
    for selected in ("sub", "."):
        r = _ok(d.run_query(cfg, "SELECT count(*) AS n FROM read_csv('sub/nested.csv.gz')", selected, 10, 0, None))
        assert isinstance(r, RowsResult) and r.rows.data == [[3]]
    r = _ok(d.run_query(cfg, "SELECT count(*) AS n FROM read_csv('*.csv', union_by_name = true)", ".", 10, 0, None))
    assert r.rows.data == [[5]]


# req: explorer, folder, files, skipped
# req: explorer, folder, glob, named files
def test_glob_entries_read_only_the_listed_files(tmp_path):
    """Hidden, symlinked and glob-named files are skipped by the listing, so the
    glob entry names its files explicitly rather than letting DuckDB expand a
    pattern that would follow the symlink out of the root; upper-case
    extensions still read, with the compression spelled out."""
    import gzip

    outside = tmp_path / "secret.csv"
    outside.write_text("id,name\n9,outside\n")
    root = tmp_path / "root"
    root.mkdir()
    (root / "A.CSV").write_text("id,name\n1,alpha\n")
    (root / "b.csv").write_text("id,name\n2,beta\n")
    (root / ".hid.csv").write_text("id,name\n8,hidden\n")
    (root / "evil.csv").symlink_to(outside)
    (root / "r[1].csv").write_text("id,name\n7,bracket\n")
    (root / "r1.csv").write_text("id,name\n3,gamma\n")
    with gzip.open(root / "C.CSV.GZ", "wt") as f:
        f.write("id,name\n4,delta\n")
    d = DuckDBDriver()
    r = _ok(d.list_tables(DuckConfig(str(root)), "."))
    assert [t["name"] for t in r.tables] == ["A.CSV", "C.CSV.GZ", "b.csv", "r1.csv", "*.csv"]
    glob = r.tables[-1]
    assert glob["query"] == "SELECT * FROM read_csv(['A.CSV', 'b.csv', 'r1.csv'])"
    assert glob["bytes"] == sum(t["bytes"] for t in r.tables if t["name"] in ("A.CSV", "b.csv", "r1.csv"))
    assert r.tables[1]["query"] == "SELECT * FROM read_csv('C.CSV.GZ', compression = 'gzip')"
    for t in r.tables:
        rows = _ok(d.run_query(DuckConfig(str(root)), t["query"], ".", 10, 0, [{"name": "id", "dir": "ASC"}]))
        assert isinstance(rows, RowsResult), (t["name"], rows)
    rows = _ok(d.run_query(DuckConfig(str(root)), glob["query"], ".", 10, 0, [{"name": "id", "dir": "ASC"}]))
    assert rows.rows.data == [[1, "alpha"], [2, "beta"], [3, "gamma"]]


def test_a_comma_is_refused_only_in_the_root(tmp_path):
    # file_search_path (the root) is a comma-separated list; subfolders only
    # appear inside string literals, where a comma is fine.
    (tmp_path / "a,b").mkdir()
    (tmp_path / "a,b" / "x.csv").write_text("id\n1\n")
    d = DuckDBDriver()
    r = _ok(d.list_databases(DuckConfig(str(tmp_path))))
    assert r.databases == [".", "a,b"]
    q = _ok(d.list_tables(DuckConfig(str(tmp_path)), "a,b")).tables[0]["query"]
    assert _ok(d.run_query(DuckConfig(str(tmp_path)), q, "a,b", 10, 0, None)).rows.data == [[1]]
    comma_root = tmp_path / "x,y"
    comma_root.mkdir()
    r = _run(DuckDBDriver().list_databases(DuckConfig(str(comma_root))))
    assert isinstance(r, Err) and "comma" in r.message


# req: explorer, folder, root gone, no file
def test_a_vanished_folder_root_is_an_error_not_a_new_database_file(tmp_path):
    # A folder session passes its selected folder; if the root is gone, opening
    # it as a file would create a .duckdb file where the folder was.
    root = tmp_path / "gone"
    out = _run(DuckDBDriver().execute_script(DuckConfig(str(root)), "SELECT 1", "."))
    assert out[0].ok is False
    assert not root.exists()


# req: explorer, folder, max entries, level
def test_folder_listing_cuts_one_level_at_the_limit(tmp_path):
    for d in ("a/x", "b", "c"):
        (tmp_path / d).mkdir(parents=True)
    d = DuckDBDriver()
    r = _ok(d.list_databases(DuckConfig(str(tmp_path)), limit=2))
    assert r.databases == [".", "a", "b"] and r.truncated is True
    # The limit cuts the shown level, never the path to the current folder.
    r = _ok(d.list_databases(DuckConfig(str(tmp_path)), limit=1, current="c"))
    assert r.databases == [".", "c"] and r.current == "c" and r.truncated is False


# req: explorer, folder, max entries, level
# req: explorer, folder, glob, named files
def test_file_listing_stops_at_the_limit(tmp_path):
    for n in ("a.csv", "b.csv", "c.csv"):
        (tmp_path / n).write_text("id\n1\n")
    r = _ok(DuckDBDriver().list_tables(DuckConfig(str(tmp_path)), ".", limit=2))
    assert [t["name"] for t in r.tables] == ["a.csv", "b.csv", "*.csv"] and r.truncated is True
    assert r.tables[-1]["query"] == "SELECT * FROM read_csv(['a.csv', 'b.csv'])"
    r = _ok(DuckDBDriver().list_tables(DuckConfig(str(tmp_path)), ".", limit=3))
    assert r.truncated is False


# req: connect, folder, comma
def test_test_and_connect_agree_on_a_comma_root(tmp_path):
    # Test used to pass a root that connecting then refused.
    comma = tmp_path / "a,b"
    comma.mkdir()
    d = DuckDBDriver()
    assert _run(d.test(DuckConfig(str(comma))))["ok"] is False
    assert isinstance(_run(d.list_databases(DuckConfig(str(comma)))), Err)


def test_a_cancelled_query_stops_in_its_thread(duck_path):
    """Cancelling the await does not stop the thread: the query is interrupted,
    or asyncio.run would wait here for it to finish."""

    async def go():
        heavy = "SELECT count(*) FROM range(100000000) a, range(100000000) b"
        task = asyncio.create_task(DuckDBDriver().run_query(DuckConfig(duck_path), heavy, None, 1, 0, None))
        await asyncio.sleep(0.3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    started = time.monotonic()
    asyncio.run(go())
    assert time.monotonic() - started < 10


def test_a_query_cannot_leave_its_wrapper_to_run_more_statements(folder, tmp_path):
    leak = tmp_path / "leak.csv"
    escape = f"SELECT 1) AS a; COPY (SELECT 42 AS n) TO '{leak}'; SELECT * FROM (SELECT 1 AS x"
    r = _run(DuckDBDriver().run_query(DuckConfig(folder), escape, ".", 10, 0, None))
    assert isinstance(r, Err) and "one read-only query" in r.message
    assert not leak.exists()


# req: scripts, files, duckdb, busy
def test_a_script_fails_when_a_query_keeps_the_file_past_the_wait(duck_path, monkeypatch):
    monkeypatch.setattr(duckdb_mod, "_GATE_WAIT_SECONDS", 0.1)
    reader = duckdb_mod._open(duck_path, None)
    try:
        (r,) = _run(DuckDBDriver().execute_script(DuckConfig(duck_path), "SELECT 1", None))
        assert r.ok is False and "database file busy" in r.message
    finally:
        duckdb_mod._close(reader)


# req: scripts, files, duckdb, busy
def test_a_query_fails_when_a_script_keeps_the_file_past_the_wait(duck_path, monkeypatch):
    monkeypatch.setattr(duckdb_mod, "_GATE_WAIT_SECONDS", 0.1)
    query = "SELECT id FROM items"
    script = duckdb_mod._open(duck_path, None, read_only=False)
    try:
        r = _run(DuckDBDriver().run_query(DuckConfig(duck_path), query, None, 10, 0, None))
        assert isinstance(r, Err) and "database file busy" in r.message
    finally:
        duckdb_mod._close(script)
    _ok(DuckDBDriver().run_query(DuckConfig(duck_path), query, None, 10, 0, None))


# --- a folder inside AGENT_FILE_PATHS ----------------------------------------


@pytest.fixture
def limited(tmp_path, monkeypatch):
    """A folder in AGENT_FILE_PATHS, with symlinks out of it, beside a secret and
    a sibling whose name it starts."""
    root = tmp_path / "notes"
    (root / "sub").mkdir(parents=True)
    (root / "STATUS.md").write_text("# On track")
    (root / "items.csv").write_text("id,name\n1,alpha\n")
    (root / "more.csv").write_text("id,name\n2,beta\n")
    (root / "sub" / "deep.csv").write_text("id\n7\n")
    (tmp_path / "secret.md").write_text("TOP SECRET")
    (tmp_path / "notes-old").mkdir()
    (tmp_path / "notes-old" / "x.md").write_text("TOP SECRET")
    (root / "link.md").symlink_to(tmp_path / "secret.md")
    (root / "up").symlink_to(tmp_path, target_is_directory=True)
    monkeypatch.setenv("AGENT_FILE_PATHS", str(root))
    return root


def _read(root, path) -> RowsResult | Err:
    return _run(DuckDBDriver().run_sql(DuckConfig(str(root)), f"SELECT content FROM read_text('{path}')", ".", 10))


def test_a_limited_folder_reads_its_own_files_and_nothing_outside(limited, tmp_path, monkeypatch):
    r = _read(limited, limited / "STATUS.md")
    assert isinstance(r, RowsResult) and r.rows.data == [["# On track"]]
    for path in (
        tmp_path / "secret.md",
        f"{limited}/../secret.md",
        limited / "link.md",
        limited / "up" / "secret.md",
        tmp_path / "notes-old" / "x.md",
        tmp_path / "*",
        limited / "*.md",  # matches the symlink
        limited / "up" / "*",
    ):
        r = _read(limited, path)
        assert isinstance(r, Err) and "Permission" in r.message, path
    # DuckDB's own spill folder, `.tmp` in the working folder, is no way out.
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".tmp").mkdir()
    (tmp_path / ".tmp" / "x.md").write_text("TOP SECRET")
    assert isinstance(_read(limited, tmp_path / ".tmp" / "x.md"), Err)


def test_a_folder_named_through_a_symlink_is_limited_to_where_it_leads(limited, tmp_path):
    (tmp_path / "alias").symlink_to(limited, target_is_directory=True)
    r = _read(tmp_path / "alias", tmp_path / "alias" / "STATUS.md")
    assert isinstance(r, RowsResult)
    assert isinstance(_read(tmp_path / "alias", tmp_path / "secret.md"), Err)


# req: explorer, folder, files, full path
def test_a_limited_folder_takes_full_paths_and_lists_its_files_by_them(limited, tmp_path, monkeypatch):
    d, cfg = DuckDBDriver(), DuckConfig(str(limited))
    assert isinstance(_read(limited, "STATUS.md"), Err)
    # Nor is a relative path read from the server's working folder.
    monkeypatch.chdir(tmp_path)
    assert isinstance(_read(limited, "secret.md"), Err)
    tables = _ok(d.list_tables(cfg, ".")).tables
    assert [(t["name"], t["path"]) for t in tables] == [
        ("items.csv", "items.csv"),
        ("more.csv", "more.csv"),
        ("*.csv", None),
    ]
    assert tables[0]["query"] == f"SELECT * FROM read_csv('{limited}/items.csv')"
    assert len(_ok(d.run_query(cfg, tables[2]["query"], ".", 10, 0, None)).rows.data) == 2
    (deep,) = _ok(d.list_tables(cfg, "sub")).tables
    assert _ok(d.run_query(cfg, deep["query"], "sub", 10, 0, None)).rows.data == [[7]]


def test_a_script_on_a_limited_folder_cannot_lift_the_limit_and_writes_only_inside(limited, tmp_path):
    d, cfg = DuckDBDriver(), DuckConfig(str(limited))
    for sql in (
        "SET enable_external_access = true",
        "SET allowed_directories = ['/']",
        "RESET allowed_directories",
        f"SET temp_directory = '{tmp_path}'",
        f"COPY (SELECT 1) TO '{tmp_path}/out.csv'",
        f"ATTACH '{tmp_path}/out.duckdb'",
    ):
        (r,) = _run(d.execute_script(cfg, sql, "."))
        assert r.ok is False, sql
    # A moved search path opens nothing either.
    results = _run(
        d.execute_script(cfg, f"SET file_search_path = '{tmp_path}'; SELECT * FROM read_text('secret.md')", ".")
    )
    assert results[-1].ok is False
    assert not list(tmp_path.glob("out.*"))
    (r,) = _run(d.execute_script(cfg, f"COPY (SELECT 1) TO '{limited}/out.csv'", "."))
    assert r.ok and (limited / "out.csv").exists()


# req: scripts, files, no reach, logging
# req: scripts, files, no reach, logging, off
@pytest.mark.parametrize("kind", ["file", "memory", "folder"])
def test_a_script_logs_in_memory_only_and_can_still_set_options(limited, duck_path, tmp_path, kind):
    # Logging to a file it may not open makes DuckDB abort the process on close.
    path, db = {"file": (duck_path, None), "memory": (":memory:", None), "folder": (str(limited), ".")}[kind]
    d, cfg = DuckDBDriver(), DuckConfig(path)
    for sql in (
        f"SELECT * FROM enable_logging(storage='file', storage_path='{tmp_path}/log')",
        f"CALL enable_logging(storage='file', storage_path='{tmp_path}/log')",
        "SET logging_sink = 'stdout'",
        "SET lock_configuration = false",
        "SET allowed_configs = ['logging_sink']",
    ):
        (r,) = _run(d.execute_script(cfg, sql, db))
        assert not r.ok and "locked" in r.message, sql
    results = _run(d.execute_script(cfg, "SET threads = 2; SELECT current_setting('threads')", db))
    rows = results[-1].rows
    assert rows is not None and rows.data == [[2]]
    rows = _run(d.execute_script(cfg, "SELECT current_setting('enable_logging')", db))[-1].rows
    assert rows is not None and rows.data == [[False]]
    script = "SET enable_logging = true; SELECT 42; SELECT message FROM duckdb_logs"
    rows = _run(d.execute_script(cfg, script, db))[-1].rows
    assert rows is not None and any("SELECT 42" in message for (message,) in rows.data)


# req: connect, read only, refused, explain
@pytest.mark.parametrize(
    "head",
    [
        "",
        "EXPLAIN ",
        "EXPLAIN ANALYZE ",
        "explain /* x */ analyze ",
        "EXPLAIN (ANALYZE, FORMAT json) ",
        "-- c\nEXPLAIN ANALYZE ",
    ],
)
def test_no_read_runs_a_copy_not_even_explained(folder, tmp_path, head):
    leak = tmp_path / "leak.csv"
    sql = f"{head}COPY (SELECT 42 AS n) TO '{leak}'"
    d, cfg = DuckDBDriver(), DuckConfig(folder, read_only=True)
    assert isinstance(_run(d.run_sql(cfg, sql, ".", 10)), Err)
    (r,) = _run(d.execute_script(cfg, sql, "."))
    assert r.ok is False
    assert not leak.exists()


# req: connect, read only, refused, describe
def test_listing_a_querys_fields_runs_nothing_after_it(folder, tmp_path):
    leak = tmp_path / "leak.csv"
    d, cfg = DuckDBDriver(), DuckConfig(folder, read_only=True)
    assert isinstance(_run(d.describe_query(cfg, f"SELECT 1; COPY (SELECT 42) TO '{leak}'", ".")), Err)
    assert not leak.exists()


# req: connect, read only, refused, explain
@pytest.mark.parametrize(
    "sql",
    [
        "EXPLAIN SELECT 1",
        "EXPLAIN ANALYZE SELECT 1",
        "EXPLAIN (FORMAT json) SELECT 1",
        "EXPLAIN (SELECT 1)",
        "EXPLAIN WITH a AS (SELECT 1) SELECT * FROM a",
    ],
)
def test_a_query_can_still_be_explained(sql):
    assert isinstance(_run(DuckDBDriver().run_sql(DuckConfig(":memory:"), sql, None, 10)), RowsResult)
