"""`queryview render` writes results as one HTML file (docs/specs/render.md)."""

from __future__ import annotations

import asyncio
import json
import re
import socket
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from queryview import connect, render, serving
from queryview.drivers.sqlite import SqliteConfig


@pytest.fixture(autouse=True)
def bundle(tmp_path, monkeypatch) -> Iterator[Path]:
    """A built frontend holding a stand-in widget bundle."""
    root = tmp_path / "static"
    root.mkdir()
    (root / "widgets.js").write_text("// bundle </script> <!--")
    monkeypatch.setenv("STATIC_ROOT", str(root))
    serving.static_root.cache_clear()
    yield root
    serving.static_root.cache_clear()


@pytest.fixture(autouse=True)
def shop(tmp_path, monkeypatch) -> Iterator[Path]:
    """A SQLite file with `items`, the environment connection `shop`."""
    path = tmp_path / "shop.sqlite"
    with closing(sqlite3.connect(path)) as con:
        con.execute("create table items(id integer, name text)")
        con.executemany("insert into items values (?, ?)", [(i, f"item {i}") for i in range(1, 1002)])
        con.commit()
    _env(monkeypatch, 0, NAME="shop", TYPE="sqlite", PATH=str(path))
    yield path
    connect._session_conns.pop(connect.AGENT_CONNS, None)


def _env(monkeypatch, n: int, **fields: str) -> None:
    for key, value in fields.items():
        monkeypatch.setenv(f"QV_CONNECTION_{n}_{key}", value)


@pytest.fixture
def out(tmp_path) -> Path:
    return tmp_path / "out.html"


def _script(out: Path, sql: str, connection: str = "shop") -> int:
    return render.main(["--script", sql, "--connection", connection, "--out", str(out)])


def _data(out: Path) -> dict[str, Any]:
    found = re.search(r'<script type="application/json" id="qv-data">(.*?)</script>', out.read_text(), re.S)
    assert found
    return json.loads(found[1])


def _one_line(capsys, text: str) -> None:
    err = capsys.readouterr().err
    assert text in err and err.count("\n") == 1, err


# req: render, script, read only
def test_a_write_is_refused(shop, out):
    assert _script(out, "delete from items") == 1
    assert "readonly" in out.read_text()
    with closing(sqlite3.connect(shop)) as con:
        assert con.execute("select count(*) from items").fetchone() == (1001,)


# req: render, script, cap
def test_rows_are_capped(out):
    assert _script(out, "select * from items; select * from items limit 1000") == 0
    assert [len(r["data"]) for r in _data(out).values()] == [1000, 1000]
    assert out.read_text().count("First 1,000 rows") == 1


# req: render, script, stop
def test_stops_at_the_first_failure(out):
    assert _script(out, "select 1 as a; select nope; select 2 as b") == 1
    assert list(_data(out)) == ["q0"]
    assert "no such column: nope" in out.read_text()
    assert "select 2" not in out.read_text()


# req: render, script, stop
def test_an_unreachable_database_is_a_failed_statement(out, monkeypatch):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))  # bound and not listening: a connect is refused
        port = str(s.getsockname()[1])
        _env(monkeypatch, 1, NAME="down", TYPE="postgres", HOST="127.0.0.1", PORT=port, USERNAME="u", DATABASE="d")
        assert _script(out, "select 1", "down") == 1
    assert 'class="error"' in out.read_text() and _data(out) == {}


# req: render, connection, resolved
def test_locked_and_unknown_connections_are_refused(shop, out, capsys):
    async def save_locked() -> None:
        await connect._ensure_schema()
        await connect._save_active_connection("vault", SqliteConfig(path=str(shop)), "sqlite")
        assert (await connect.lock_connection("s", "vault", "open sesame"))["ok"]

    asyncio.run(save_locked())
    try:
        assert _script(out, "select 1", "vault") == 1
        _one_line(capsys, 'connection "vault" is locked')
    finally:
        assert asyncio.run(connect.delete_connection("s", "vault", "open sesame"))["ok"]
    assert _script(out, "select 1", "nope") == 1
    _one_line(capsys, 'unknown connection "nope"')
    assert not out.exists()


# req: render, connection, resolved
def test_a_bad_environment_connection_is_a_message(out, capsys, monkeypatch):
    _env(monkeypatch, 1, NAME="typo", TYPE="oracle")
    assert _script(out, "select 1") == 1
    _one_line(capsys, "QV_CONNECTION_1_TYPE: unknown connection type")


# req: render, page, escaped
def test_cells_and_statements_are_data(out):
    nasty = "</script><!--<b>&"
    assert _script(out, f"select '{nasty}' as a") == 0
    assert _data(out)["q0"]["data"] == [[nasty]]
    page = out.read_text()
    assert "<b>" not in page and "<!--" not in page
    assert page.count("</script>") == page.count("<script")


# req: render, page, policy
def test_the_policy_allows_no_network(out):
    _script(out, "select 1")
    policy = re.search(r'http-equiv="Content-Security-Policy" content="([^"]*)"', out.read_text())
    assert policy and "default-src 'none'" in policy[1]
    assert "http" not in policy[1] and "*" not in policy[1]


# req: render, page, no bundle
def test_no_built_frontend_is_a_message(bundle, out, capsys):
    (bundle / "widgets.js").unlink()
    assert _script(out, "select 1") == 1
    _one_line(capsys, "npm run build")
    assert not out.exists()


# req: render, out, overwritten
def test_out_is_replaced(out, tmp_path, capsys):
    out.write_text("old")
    assert _script(out, "select 1") == 0
    assert "old" not in out.read_text()
    capsys.readouterr()
    assert _script(tmp_path / "missing" / "out.html", "select 1") == 1
    _one_line(capsys, "cannot write")


# req: render, out, report
def test_the_command_says_what_the_file_holds(out, capsys):
    assert _script(out, "select 1") == 0
    said = capsys.readouterr().out
    assert str(out) in said and "query results in plain text" in said


@pytest.mark.parametrize("sql", ["", "  ", ";"])
def test_a_script_without_a_statement_is_a_usage_error(sql, out):
    with pytest.raises(SystemExit) as e:
        _script(out, sql)
    assert e.value.code == 2 and not out.exists()
