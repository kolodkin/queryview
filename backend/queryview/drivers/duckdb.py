"""DuckDB driver: file-based, no network, no picker. The synchronous duckdb
library is driven in a worker thread so the event loop is never blocked.

Opens of one database file share a reader/writer gate: queries run side by
side, and a script waits until they close rather than failing to open."""

from __future__ import annotations

import asyncio
import os
import re
import threading
from contextlib import suppress
from dataclasses import asdict, dataclass
from typing import Any

import duckdb

from .base import (
    DEFAULT_LIST_LIMIT,
    RUN_SQL_TIMEOUT_SECONDS,
    SCRIPT_ROW_CAP,
    Column,
    DatabasesResult,
    Err,
    FieldsResult,
    QueryRows,
    RowsResult,
    StatementResult,
    TablesResult,
    TextResult,
    build_order_by,
    error_message,
    in_agent_paths,
    mask_sql,
    parse_read_only,
    run_read_only_script,
    run_script,
    to_csv,
    to_json_value,
    wrap_paginated,
)


@dataclass(frozen=True)
class DuckConfig:
    path: str
    read_only: bool = False  # scripts run read-only too (docs/user_guide/connect.md)


def parse_duck_config(body: Any) -> tuple[DuckConfig | None, str | None]:
    b = body if isinstance(body, dict) else {}
    raw = b.get("path")
    path = raw.strip() if isinstance(raw, str) else ""
    read_only, err = parse_read_only(body)
    if err:
        return None, err
    return DuckConfig(path=path or ":memory:", read_only=read_only), None


def _is_folder(path: str) -> bool:
    """Folder mode: `path` is a directory of data files rather than a .duckdb file."""
    return path != ":memory:" and os.path.isdir(path)


def _folder_error(path: str) -> str | None:
    """Why a folder-mode root cannot be used, or None. Shared by Test and
    connect so the two never disagree."""
    if "," in os.path.abspath(path):  # file_search_path reads a comma as a list separator
        return "a DuckDB folder path cannot contain a comma"
    if not os.access(path, os.R_OK | os.X_OK):
        return f"cannot read {path}"
    return None


def _resolve_folder(root: str, rel: str | None) -> str:
    """The deepest folder along the relative path `rel` that still exists under
    `root`, checked one step at a time ("." when none). A path with an empty,
    `.`/`..` or hidden step is refused whole; a missing or symlinked step ends
    the walk there, so a vanished folder resolves to its nearest parent."""
    parts = (rel or ".").split("/")
    if any(p == "" or p.startswith(".") for p in parts):  # also ".", "..", hidden
        return "."
    found = "."
    for i in range(len(parts)):
        step = "/".join(parts[: i + 1])
        path = os.path.join(root, step)
        if os.path.islink(path) or not os.path.isdir(path):
            break
        found = step
    return found


def _list_folders(root: str, current: str | None, limit: int) -> tuple[list[str], str, bool]:
    """One level: the root ("."), the resolved current folder and its parent
    chain, and up to `limit` of its own subfolders; then the resolved folder,
    and whether it has more subfolders. Hidden names, symlinks and an
    unreadable folder are skipped; the limit never cuts the path itself."""
    current = _resolve_folder(root, current)
    try:
        with os.scandir(os.path.join(root, current)) as entries:
            names = sorted(e.name for e in entries if e.is_dir(follow_symlinks=False) and not e.name.startswith("."))
    except OSError:
        names = []
    parts = [] if current == "." else current.split("/")
    chain = ["/".join(parts[: i + 1]) for i in range(len(parts))]
    prefix = "" if current == "." else current + "/"
    shown = {*chain, *(prefix + n for n in names[:limit])}
    return [".", *sorted(shown)], current, len(names) > limit


def _sql_str(value: str) -> str:
    """`value` as a single-quoted SQL string literal."""
    return "'" + value.replace("'", "''") + "'"


# DuckDB refuses to open a database file read-write while a read-only
# connection to it is open in this process, and the reverse ("a different
# configuration than existing connections"). So opens of one file go through a
# reader/writer gate: queries share it, a script waits until they close.
_GATE_WAIT_SECONDS = 30
_gates: dict[str, threading.Condition] = {}
_holders: dict[str, int] = {}  # path -> open read-only count, or -1 while a writer holds it
_gates_lock = threading.Lock()
_releases: dict[int, str] = {}  # id(connection) -> the path it holds


def _enter(path: str, read_only: bool) -> None:
    with _gates_lock:
        gate = _gates.setdefault(path, threading.Condition())
    with gate:
        free = (lambda: _holders.get(path, 0) >= 0) if read_only else (lambda: _holders.get(path, 0) == 0)
        if not gate.wait_for(free, _GATE_WAIT_SECONDS):
            raise TimeoutError(f"database file busy for {_GATE_WAIT_SECONDS}s")
        _holders[path] = _holders.get(path, 0) + 1 if read_only else -1


def _leave(path: str) -> None:
    gate = _gates[path]
    with gate:
        _holders[path] = 0 if _holders[path] < 0 else _holders[path] - 1
        gate.notify_all()


_ROW_STATEMENTS = {
    duckdb.StatementType.SELECT,
    duckdb.StatementType.PRAGMA,
    duckdb.StatementType.EXPLAIN,
    duckdb.StatementType.CALL,
}


def _is_status(stmt: str) -> bool:
    """True for a statement that returns no rows of its own (DDL, DML, SET)."""
    parsed = duckdb.extract_statements(stmt)
    return bool(parsed) and parsed[0].type not in _ROW_STATEMENTS


def _close(con: duckdb.DuckDBPyConnection) -> None:
    """Close a connection from _open, letting a waiting open of its file in."""
    try:
        con.close()
    finally:
        path = _releases.pop(id(con), None)
        if path is not None:
            _leave(path)


def _locked() -> dict[str, Any]:
    """connect() options that keep DuckDB's log in memory and leave every other option
    settable: a log file it may not open makes DuckDB abort the process on close.
    See docs/specs/scripts.md, "DuckDB logging"."""
    con = duckdb.connect(":memory:")
    try:
        names = {n for (n,) in con.execute("SELECT name FROM duckdb_settings()").fetchall()}
    finally:
        con.close()
    names -= {"logging_sink", "lock_configuration", "allowed_configs"}  # DuckDB refuses the last two here
    return {"allowed_configs": f"[{','.join(sorted(names))}]", "lock_configuration": "true"}


# Given to connect(), not SET after it: connections to one file share their options.
_LOCKED = _locked()


def _open(path: str, database: str | None, read_only: bool = True):
    # Folder mode has no database file: an in-memory connection.
    if _is_folder(path):
        limited = in_agent_paths(path)
        con = duckdb.connect(":memory:", config=_LOCKED if limited else {})
        try:
            if limited:
                # Limited to itself, whoever uses it. DuckDB then refuses a relative
                # path, so its queries name full ones. In this order: SQL can change
                # none of it once external access is off.
                con.execute("SET temp_directory = ''")  # else DuckDB allows its spill folder too
                con.execute(f"SET allowed_directories = [{_sql_str(os.path.realpath(path))}]")
                con.execute("SET enable_external_access = false")
            else:
                # `read_csv('sub/x.csv')` resolves the same whichever folder is
                # selected; the connection can read any local file.
                con.execute(f"SET file_search_path = {_sql_str(path)}")
        except BaseException:
            con.close()
            raise
        return con
    if database is not None:  # only folder mode selects one: the folder is gone
        raise FileNotFoundError(f"folder not found: {path}")
    # read_only avoids lock contention between concurrent describe/query opens.
    if path == ":memory:":
        con = duckdb.connect(path, config=_LOCKED)  # :memory: cannot be read_only, and no file is shared
    else:
        key = os.path.realpath(path)
        _enter(key, read_only)
        try:
            con = duckdb.connect(path, read_only=read_only, config=_LOCKED)
        except BaseException:
            _leave(key)
            raise
        _releases[id(con)] = key
    # A file/memory connection queries its own DB; it never needs other local
    # files, so block them — no read_text/read_csv/ATTACH of the host (e.g.
    # QueryView's encryption.key) through unwrapped SQL. Writes to the open DB
    # still work. DuckDB refuses to re-enable external access at runtime, so SQL
    # cannot undo this.
    try:
        con.execute("SET enable_external_access = false")
    except BaseException:
        _close(con)
        raise
    return con


# Data files a folder lists as tables: base extension -> DuckDB reader. A
# non-parquet one may also carry a .gz or .zst suffix (parquet compresses
# internally); DuckDB infers the compression from the suffix.
_READERS = {
    ".parquet": "read_parquet",
    ".csv": "read_csv",
    ".tsv": "read_csv",
    ".json": "read_json",
    ".jsonl": "read_json",
    ".ndjson": "read_json",
}
_COMPRESSIONS = (".gz", ".zst")


def _data_ext(name: str) -> tuple[str, str] | None:
    """A file name's data extension and compression suffix (`.csv`, `.gz`), or
    None when the folder lister should skip the file."""
    lower = name.lower()
    comp = next((c for c in _COMPRESSIONS if lower.endswith(c)), "")
    _stem, ext = os.path.splitext(lower[: len(lower) - len(comp)])
    if ext not in _READERS or (comp and ext == ".parquet"):
        return None
    return ext, comp


# Characters DuckDB reads as a glob pattern; a file so named is left out of the
# listing rather than silently reading a neighbour.
_GLOB_CHARS = set("*?[")


def _read_query(ext: str, comp: str, names: list[str], union: bool) -> str:
    """The browse SELECT for one file or (a glob entry) the listed files of one
    extension, as _list_files names them. Files are named explicitly, never
    as a pattern: a pattern would follow symlinks and hidden files the listing
    skips. Compression is spelled out since DuckDB only infers a lowercase suffix."""
    reader = _READERS[ext]
    source = _sql_str(names[0]) if len(names) == 1 else "[" + ", ".join(_sql_str(n) for n in names) + "]"
    extra = ", compression = 'gzip'" if comp == ".gz" else ", compression = 'zstd'" if comp == ".zst" else ""
    extra += ", union_by_name = true" if union and len(names) > 1 else ""
    return f"SELECT * FROM {reader}({source}{extra})"


def _list_files(root: str, folder: str, union: bool, limit: int) -> TablesResult:
    """The first `limit` data files directly in `folder` (relative to `root`),
    then one `*.<ext>` glob per extension with two or more of them. Queries
    name files by their path from the root, or their full path when the folder
    is limited to itself. rows is never estimated; bytes is
    the file size, stat'ed only for the files kept."""
    prefix = "" if folder == "." else folder + "/"
    base = os.path.join(os.path.abspath(root), "") if in_agent_paths(root) else ""
    with os.scandir(os.path.join(root, folder)) as it:
        matched = sorted(
            (
                (e, kind)
                for e in it
                if e.is_file(follow_symlinks=False)
                and not e.name.startswith(".")
                and not _GLOB_CHARS & set(e.name)
                and (kind := _data_ext(e.name))
            ),
            key=lambda m: m[0].name,
        )
    files = [(e.name, prefix + e.name, e.stat().st_size, kind) for e, kind in matched[:limit]]
    # `path` is the file's path from the root, for the Explorer to show; a glob has none.
    tables = [
        {"name": n, "path": p, "rows": None, "bytes": b, "query": _read_query(*kind, [base + p], union)}
        for n, p, b, kind in files
    ]
    globs: dict[tuple[str, str], list[tuple[str, int]]] = {}  # (ext, comp) -> its (path, size) files
    for _n, p, b, kind in files:
        globs.setdefault(kind, []).append((p, b))
    for kind, members in sorted(globs.items()):
        if len(members) >= 2:
            query = _read_query(*kind, [base + p for p, _ in members], union)
            name = "*" + "".join(kind)
            tables.append(
                {"name": name, "path": None, "rows": None, "bytes": sum(b for _, b in members), "query": query}
            )
    return TablesResult(tables, truncated=len(matched) > limit)


# `EXPLAIN`, `ANALYZE` and an option list, up to the statement explained; a
# parenthesis that opens a query is not an option list.
_EXPLAIN = re.compile(
    r"\s*EXPLAIN\b(?:\s*ANALYZE\b)?(?:\s*\((?!\s*(?:SELECT|WITH|FROM|VALUES|TABLE|\())[^)]*\))?", re.I
)
_READ_STATEMENTS = {duckdb.StatementType.SELECT, duckdb.StatementType.EXPLAIN}


def _require_one_read(con: duckdb.DuckDBPyConnection, sql: str, what: str) -> None:
    """Refuse `sql` unless it is a single query-shaped statement: read_only
    still lets COPY ... TO, ATTACH or INSTALL write (DESCRIBE/SHOW parse as SELECT)."""
    stmts = con.extract_statements(sql)
    ok = len(stmts) == 1 and stmts[0].type in _READ_STATEMENTS
    if ok and stmts[0].type == duckdb.StatementType.EXPLAIN:
        # EXPLAIN ANALYZE runs what it explains, a COPY ... TO included.
        text = stmts[0].query
        head = _EXPLAIN.match(mask_sql(text))
        inner = con.extract_statements(text[head.end() :]) if head else []
        ok = len(inner) == 1 and inner[0].type == duckdb.StatementType.SELECT
    if not ok:
        raise ValueError(f"{what} runs one read-only query (SELECT, DESCRIBE, SHOW, EXPLAIN...)")


def _rel_rows(rel: duckdb.DuckDBPyRelation) -> QueryRows:
    """A relation's rows as the shared result shape; it exposes DuckDB's own
    type names alongside the rows."""
    meta = [Column(name, str(t)) for name, t in zip(rel.columns, rel.types, strict=True)]
    return QueryRows(meta, [[to_json_value(v) for v in row] for row in rel.fetchall()])


def _scalar(con: duckdb.DuckDBPyConnection, sql: str) -> Any:
    """First column of the single-row result; raises if the query yields no row."""
    row = con.execute(sql).fetchone()
    if row is None:
        raise RuntimeError(f"query returned no row: {sql}")
    return row[0]


class DuckDBDriver:
    type: str = "duckdb"
    requires_database: bool = False
    ident_quote: str = '"'
    backslash_escapes: bool = False
    doubles_quotes: bool = True
    string_quote: str = "'"

    def parse_config(self, body: Any) -> tuple[DuckConfig | None, str | None]:
        return parse_duck_config(body)

    def config_to_dict(self, config: DuckConfig) -> dict[str, Any]:
        return asdict(config)

    def config_from_dict(self, data: dict[str, Any]) -> DuckConfig:
        return DuckConfig(**data)

    async def test(self, config: DuckConfig) -> dict[str, Any]:
        def _work():
            if _is_folder(config.path) and (problem := _folder_error(config.path)):
                raise ValueError(problem)
            con = _open(config.path, None)
            try:
                return _scalar(con, "SELECT 1")
            finally:
                _close(con)

        try:
            val = await asyncio.to_thread(_work)
            return {"ok": True, "message": f"Connected — SELECT 1 returned {val}"}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "message": error_message(e)}

    async def list_databases(
        self, config: DuckConfig, limit: int = DEFAULT_LIST_LIMIT, current: str | None = None
    ) -> DatabasesResult | Err:
        # Folder mode lists folders as the "databases"; a file has no picker:
        # queries run directly against it (schema-qualify in SQL).
        if not _is_folder(config.path):
            return DatabasesResult([])
        try:
            if problem := _folder_error(config.path):
                return Err(problem)
            root = os.path.abspath(config.path)
            folders, resolved, truncated = await asyncio.to_thread(_list_folders, root, current, limit)
            return DatabasesResult(folders, root=root, truncated=truncated, current=resolved)
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def list_tables(
        self, config: DuckConfig, database: str | None, union: bool = False, limit: int = DEFAULT_LIST_LIMIT
    ) -> TablesResult | Err:
        if _is_folder(config.path):
            try:
                return await asyncio.to_thread(_list_files, config.path, database or ".", union, limit)
            except Exception as e:  # noqa: BLE001
                return Err(error_message(e))

        # SHOW TABLES for the name set, joined with duckdb_tables()'s estimated
        # row count (absent for views). Bytes are distinct storage blocks ×
        # block size from pragma_storage_info — metadata only, no data scan;
        # None for views and whenever the pragma has nothing (e.g. :memory:).
        def _work():
            con = _open(config.path, database)
            try:
                names = [r[0] for r in con.execute("SHOW TABLES").fetchall()]
                est = dict(con.execute("SELECT table_name, estimated_size FROM duckdb_tables()").fetchall())
                block_size = _scalar(con, "SELECT block_size FROM pragma_database_size()")

                def _bytes(name: str) -> int | None:
                    if name not in est:  # a view — no storage of its own
                        return None
                    try:
                        blocks = _scalar(
                            con,
                            f"SELECT count(DISTINCT block_id) FROM pragma_storage_info({_sql_str(name)}) WHERE block_id >= 0",
                        )
                    except Exception:  # noqa: BLE001
                        return None
                    return blocks * block_size if blocks else None

                return [{"name": n, "rows": est.get(n), "bytes": _bytes(n)} for n in names]
            finally:
                _close(con)

        try:
            return TablesResult(await asyncio.to_thread(_work))
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def _fetch_page(
        self,
        config: DuckConfig,
        sql: str,
        database: str | None,
        limit: int,
        offset: int,
        order_by: list[dict[str, Any]] | None,
    ) -> QueryRows:
        order_clause = build_order_by(order_by, '"')
        paginated = wrap_paginated(sql, order_clause, limit, offset, alias="_qv")

        opened: list[duckdb.DuckDBPyConnection] = []

        def _work() -> QueryRows:
            con = _open(config.path, database)
            opened.append(con)
            try:
                # Wrapped, so one SELECT; more means the SQL closed the wrapper to add its own.
                _require_one_read(con, paginated, "a query")
                return _rel_rows(con.sql(paginated))
            finally:
                _close(con)

        try:
            return await asyncio.to_thread(_work)
        except asyncio.CancelledError:
            # Cancelling the await leaves the thread running: stop its query.
            for con in opened:
                with suppress(duckdb.Error):
                    con.interrupt()
            raise

    async def run_query(
        self,
        config: DuckConfig,
        sql: str,
        database: str | None,
        limit: int,
        offset: int,
        order_by: list[dict[str, Any]] | None,
    ) -> RowsResult | Err:
        try:
            return RowsResult(await self._fetch_page(config, sql, database, limit, offset, order_by))
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def run_sql(self, config: DuckConfig, sql: str, database: str | None, max_rows: int) -> RowsResult | Err:
        def _work() -> QueryRows:
            con = _open(config.path, database)
            timer = threading.Timer(RUN_SQL_TIMEOUT_SECONDS, con.interrupt)  # DuckDB has no server-side limit
            timer.start()
            try:
                _require_one_read(con, sql, "run_sql")
                rel = con.sql(sql)
                return QueryRows([], []) if rel is None else _rel_rows(rel.limit(max_rows))
            finally:
                timer.cancel()
                _close(con)

        try:
            return RowsResult(await asyncio.to_thread(_work))
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def export_csv(
        self,
        config: DuckConfig,
        sql: str,
        database: str | None,
        limit: int,
        offset: int,
        order_by: list[dict[str, Any]] | None,
    ) -> TextResult | Err:
        try:
            rows = await self._fetch_page(config, sql, database, limit, offset, order_by)
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))
        return TextResult(to_csv([c.name for c in rows.meta], rows.data))

    async def describe_query(self, config: DuckConfig, sql: str, database: str | None) -> FieldsResult | Err:
        inner = sql.rstrip().rstrip(";")

        def _work():
            con = _open(config.path, database)
            try:
                # DuckDB's DESCRIBE returns (column_name, column_type, ...).
                describe = f"DESCRIBE {inner}"
                _require_one_read(con, describe, "a query")
                return con.execute(describe).fetchall()
            finally:
                _close(con)

        try:
            rows = await asyncio.to_thread(_work)
            return FieldsResult([{"name": r[0], "type": r[1]} for r in rows])
        except Exception as e:  # noqa: BLE001
            return Err(error_message(e))

    async def execute_script(self, config: DuckConfig, sql: str, database: str | None) -> list[StatementResult]:
        if config.read_only:
            return await run_read_only_script(self, config, sql, database)

        # Otherwise read-write, unlike every other open: the one path that writes.
        # Statements share the connection (temp tables, BEGIN/COMMIT), each run
        # in the worker thread so the event loop never blocks.
        def run_one_sync(con: duckdb.DuckDBPyConnection, stmt: str) -> StatementResult:
            try:
                # sql() yields a relation; DDL/DML/SET (not RETURNING) yield one
                # bare "Count" or "Success" column, reported as a status. The
                # relation is lazy: it runs on fetch, so that stays inside the try.
                rel = con.sql(stmt)
                if rel is None or (_is_status(stmt) and rel.columns in (["Count"], ["Success"])):
                    if rel is not None:
                        rel.fetchall()
                    return StatementResult(stmt, True, status="OK")
                return StatementResult(stmt, True, rows=_rel_rows(rel.limit(SCRIPT_ROW_CAP + 1)))
            except Exception as e:  # noqa: BLE001
                return StatementResult(stmt, False, message=error_message(e))

        try:
            con = await asyncio.to_thread(_open, config.path, database, False)
        except Exception as e:  # noqa: BLE001
            # The open itself failed: report it against the whole script.
            return [StatementResult(sql, False, message=error_message(e))]
        try:
            return await run_script(sql, lambda stmt: asyncio.to_thread(run_one_sync, con, stmt))
        finally:
            _close(con)
