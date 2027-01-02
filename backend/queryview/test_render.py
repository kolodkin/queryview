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
from queryview.drivers import graphql_mock, held
from queryview.drivers.sqlite import SqliteConfig
from queryview.render_page import Section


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
    found = re.search(r'<script type="application/json" id="qv-rendered">(.*?)</script>', out.read_text(), re.S)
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


@pytest.fixture
def library(tmp_path, monkeypatch) -> Path:
    """`books` and the `authors` a foreign key links them to, on connection `library`."""
    path = tmp_path / "library.sqlite"
    with closing(sqlite3.connect(path)) as con:
        con.executescript("""
            create table authors(id integer primary key, name text);
            create table books(id integer primary key, title text, author_id integer references authors(id));
            create table notes(id integer primary key, body text);
            insert into authors values (1, 'Ada'), (2, 'Ben');
            insert into books values (1, 'Maps', 1), (2, 'Tides', 1), (3, 'Bread', 2), (4, 'Salt', null);
            insert into notes values (1, 'x');
        """)
    _env(monkeypatch, 1, NAME="library", TYPE="sqlite", PATH=str(path))
    return path


def _explorer(out: Path, view: str, *options: str) -> int:
    return render.main(["--explorer", view, "--out", str(out), *options])


# req: render, explorer, url
def test_an_explorer_url_gives_rows_sorted_filtered_and_cut(library, out):
    view = "table=books&connection=library&where=id > 1&order=id:desc&field=title"
    encoded = "localhost:8312/explorer?session=s1&" + view.replace(" ", "+").replace(">", "%3E")
    for text in (view, "?" + view, encoded, "HTTP://" + encoded + "#top", "http://[x/explorer?" + view):
        assert _explorer(out, text) == 0
        grid = _data(out)["q0"]
        assert ([c["name"] for c in grid["meta"]], grid["data"]) == (["title"], [["Salt"], ["Bread"], ["Tides"]])


# req: render, explorer, linked, rows
def test_linked_rows_follow_the_same_rows(library, out):
    assert _explorer(out, "table=books&connection=library&where=id > 1&order=id:desc&field=title") == 0
    linked = _data(out)["q1"]
    assert [c["type"] for c in linked["meta"]] == ["Node", "Relationship", "Node"]
    ends = [(n["properties"]["title"], m and m["properties"]["name"]) for n, _, m in linked["data"]]
    assert ends == [("Salt", None), ("Bread", "Ben"), ("Tides", "Ada")]


# req: render, explorer, linked, rows
def test_linked_rows_stop_at_the_caps(library, out):
    with closing(sqlite3.connect(library)) as con:
        con.executemany("insert into books values (?, 'more', 1)", [(i,) for i in range(5, 100)])
        con.commit()
    assert _explorer(out, "table=books&connection=library") == 0
    assert len({n["id"] for n, _, _ in _data(out)["q1"]["data"]}) == 50
    assert 'query="q1" limit="1000"' in out.read_text()  # the graph opens whole
    assert _explorer(out, "table=authors&connection=library&order=id:asc") == 0
    assert [n["properties"]["name"] for n, _, _ in _data(out)["q1"]["data"]] == ["Ada"] * 20 + ["Ben"]


# req: render, explorer, key
def test_a_table_without_links_is_a_grid_alone(library, out):
    assert _explorer(out, "table=notes&connection=library") == 0
    assert list(_data(out)) == ["q0"]


# req: render, explorer, rows
def test_a_big_table_is_cut_with_a_note(out):
    assert _explorer(out, "table=items&connection=shop") == 0
    assert len(_data(out)["q0"]["data"]) == 1000 and "First 1,000 rows" in out.read_text()


# req: render, explorer, url, options
def test_options_win_over_the_url(library, out):
    assert _explorer(out, "table=notes&connection=shop&db=x", "--connection", "library", "--database", "main") == 0
    assert _data(out)["q0"]["data"] == [[1, "x"]]


# req: render, explorer, url, refused
@pytest.mark.parametrize(
    ("view", "message"),
    [
        ("connection=library", "table"),
        ("table=books", "connection"),
        ("table=nope&connection=library", 'no table "nope"'),
        ("table=books&connection=library&order=id", "order=id"),
        ("table=books&connection=library&field=nope", 'no column "nope"'),
    ],
)
def test_a_bad_url_is_a_message(library, out, capsys, view, message):
    assert _explorer(out, view) == 1
    _one_line(capsys, message)
    assert not out.exists()


# req: render, explorer, url, refused
def test_where_is_refused_on_graphql(gql, out, capsys, monkeypatch):
    _env(monkeypatch, 1, NAME="api", TYPE="graphql", URL=f"{gql}/graphql")
    assert _explorer(out, "table=items&connection=api&where=id > 1") == 1
    _one_line(capsys, "where")


# req: render, explorer, rest, refused
def test_a_rest_connection_is_refused(rest, out, capsys, monkeypatch):
    _env(monkeypatch, 1, NAME="api", TYPE="rest", SCHEMA_URL=f"{rest}/openapi.json")
    assert _explorer(out, "table=/things&connection=api") == 1
    _one_line(capsys, "--explorer does not work on a REST connection: render a script instead")


# req: render, explorer, where
def test_a_condition_cannot_write(library, out):
    assert _explorer(out, "table=books&connection=library&where=1%3D1); delete from books; --") == 1
    with closing(sqlite3.connect(library)) as con:
        assert con.execute("select count(*) from books").fetchone() == (4,)


# req: render, explorer, where
def test_a_cypher_condition_goes_before_the_return():
    query = "MATCH (n:`Item`) RETURN n"
    assert render.with_where(query, "n.id > 1", "neo4j") == "MATCH (n:`Item`) WHERE (n.id > 1) RETURN n"
    assert render.with_where("SELECT * FROM t", "a = 1", "mysql") == "SELECT * FROM t WHERE (a = 1)"
    assert render.with_where(query, "", "neo4j") == query


# req: render, explorer, failed
def test_a_refused_condition_is_in_the_page(library, out):
    assert _explorer(out, "table=books&connection=library&where=nope = 1") == 1
    assert "no such column: nope" in out.read_text() and _data(out) == {}


@pytest.mark.parametrize("argv", [[], ["--script", "select 1", "--explorer", "table=t", "--connection", "shop"]])
def test_script_or_explorer_not_both(argv, out):
    with pytest.raises(SystemExit) as e:
        render.main([*argv, "--out", str(out)])
    assert e.value.code == 2


def test_a_script_needs_a_connection(out):
    with pytest.raises(SystemExit) as e:
        render.main(["--script", "select 1", "--out", str(out)])
    assert e.value.code == 2


# req: render, explorer, graphql, more
def test_a_graphql_field_gives_one_page(gql, out, monkeypatch):
    monkeypatch.setattr(render, "GRAPHQL_ROW_CAP", 2)
    _env(monkeypatch, 1, NAME="api", TYPE="graphql", URL=f"{gql}/graphql")
    assert _explorer(out, "table=itemsConnection&connection=api") == 0
    assert len(_data(out)["q0"]["data"]) == 2 and "First 2 rows: there may be more." in out.read_text()


# req: render, explorer, graphql, more
def test_a_graphql_page_the_api_cuts_short_says_so(gql, out, monkeypatch):
    def three(info, first=None, after=None):
        return graphql_mock._connection(info, 3, after)

    monkeypatch.setitem(graphql_mock.ROOT, "itemsConnection", three)
    _env(monkeypatch, 1, NAME="api", TYPE="graphql", URL=f"{gql}/graphql")
    assert _explorer(out, "table=itemsConnection&connection=api") == 0
    assert len(_data(out)["q0"]["data"]) == 3 and "First 3 rows: there may be more." in out.read_text()


# req: render, explorer, linked, rows
def test_a_row_with_an_empty_key_is_left_out_of_linked_rows(tmp_path, out, monkeypatch):
    path = tmp_path / "codes.sqlite"
    with closing(sqlite3.connect(path)) as con:  # SQLite lets a text primary key be NULL
        con.executescript("""
            create table codes(c text primary key);
            create table uses(id integer primary key, c text references codes(c));
            insert into codes values (null), ('a');
            insert into uses values (1, 'a');
        """)
    _env(monkeypatch, 1, NAME="codes", TYPE="sqlite", PATH=str(path))
    assert _explorer(out, "table=codes&connection=codes") == 0
    assert len(_data(out)["q0"]["data"]) == 2
    assert [n["properties"]["c"] for n, _, _ in _data(out)["q1"]["data"]] == ["a"]


# req: render, held
def test_one_run_shares_held_connections(out, monkeypatch):
    opened: list[object] = []
    closed: list[object] = []

    class Fake(held.Held):
        async def open(self):
            opened.append(object())
            return opened[-1]

        async def close(self, conn):
            closed.append(conn)

    async def sections(*_):
        kind = Fake()
        for _ in range(2):
            async with held.connections.use(kind):
                pass
            await asyncio.sleep(0.01)  # a call's round trips: the reset runs meanwhile
        return [Section("items")]

    monkeypatch.setattr(render, "script_sections", sections)
    assert _script(out, "select 1") == 0
    assert len(opened) == 1 and closed == opened
