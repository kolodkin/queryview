"""MCP open_explorer: send the armed browser to the Explorer page of the
session's database, which it never switches on the user's session."""

from __future__ import annotations

import sqlite3

import neo4j
import pytest

from queryview import connect, mcp_server, remote
from queryview.drivers.base import DatabasesResult
from queryview.drivers.neo4j import Neo4jConfig, browse_query
from queryview.drivers.sqlite import SqliteConfig
from queryview.drivers.test_neo4j import fake_bolt
from queryview.mcp_server import new_explorer, open_explorer
from queryview.test_mcp_connections import _connected_session, _run


def _event(table, view=None, row=None, aggregate=False):
    return {"type": "explorer", "table": table, "view": view, "row": row, "aggregate": aggregate}


@pytest.fixture
def rid(monkeypatch, request):
    """An armed session on a connection with database "db" holding table "items"."""

    async def one_db(conn_type, config, limit=1000, current=None):  # DuckDB lists none; fake a picker
        return DatabasesResult(["db"]), None

    async def items(sid):
        return {"ok": True, "tables": [{"name": "items"}]}

    monkeypatch.setattr(connect, "_list_databases", one_db)
    monkeypatch.setattr(mcp_server, "list_tables", items)
    sid = remote.register(_connected_session(request.node.name))
    assert _run(connect.select_database(sid, "db"))["ok"]
    yield sid
    remote.unregister(sid)


# req: explorer, agent, push
def test_open_explorer_with_table_pushes_the_table(rid):
    assert _run(open_explorer(rid, "items")) == {"ok": True, "message": "delivered", "database": "db"}
    assert _run(remote.next_message(rid, 1.0)) == _event("items")


# req: explorer, agent, missing
def test_open_explorer_with_table_refuses_a_missing_table(rid):
    out = _run(open_explorer(rid, "nope"))
    assert out == {"ok": False, "message": 'no table "nope" in db', "database": "db"}
    assert _run(remote.next_message(rid, 0.1)) is None


# req: explorer, agent, push
def test_open_explorer_without_a_table(rid):
    assert _run(open_explorer(rid))["ok"] is True
    assert _run(remote.next_message(rid, 1.0)) == _event(None)


# req: explorer, agent, missing
def test_open_explorer_with_table_trusts_a_truncated_list(rid, monkeypatch):
    async def truncated(sid):
        return {"ok": True, "tables": [{"name": "items"}], "truncated": True}

    monkeypatch.setattr(mcp_server, "list_tables", truncated)
    assert _run(open_explorer(rid, "past_the_cap"))["ok"] is True
    assert _run(remote.next_message(rid, 1.0)) == _event("past_the_cap")


@pytest.fixture
def kitchen(tmp_path, monkeypatch, request):
    """An armed session on a SQLite file: chefs, their dishes (a composite key) and an unlinked table."""
    monkeypatch.setenv("AGENT_FILE_PATHS", str(tmp_path))
    path = tmp_path / "kitchen.sqlite"
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE chefs (id INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE dishes (code TEXT COLLATE NOCASE, ed INT, chef_id INTEGER REFERENCES chefs(id), PRIMARY KEY (code, ed));
        CREATE TABLE notes (body TEXT, chef_id INTEGER REFERENCES chefs(id));
        CREATE TABLE tags (id INTEGER PRIMARY KEY);
        INSERT INTO chefs VALUES (1, 'Ada'), (2, 'Marco');
        INSERT INTO dishes VALUES ('Soup', 1, 2);
        """
    )
    con.close()
    sid = remote.register(_connected_session(request.node.name, SqliteConfig(str(path)), "sqlite"))
    yield sid
    remote.unregister(sid)


# req: explorer, agent, graph, push
def test_open_explorer_pushes_the_view_and_the_rows_node_id(kitchen):
    assert _run(open_explorer(kitchen, "chefs", view="graph", row=2, aggregate=True))["ok"] is True
    assert _run(remote.next_message(kitchen, 1.0)) == _event("chefs", "graph", '["chefs","2"]', True)
    # Without a row the graph opens empty.
    assert _run(open_explorer(kitchen, "chefs", view="both"))["ok"] is True
    assert _run(remote.next_message(kitchen, 1.0)) == _event("chefs", "both")


# req: explorer, agent, graph, key
@pytest.mark.parametrize(
    ("table", "row", "node"),
    [
        ("dishes", ["Soup", 1], '["dishes","Soup","1"]'),
        ("dishes", ["sOUP", "1"], '["dishes","Soup","1"]'),
        ("chefs", "02", '["chefs","2"]'),
    ],
)
def test_open_explorer_pushes_the_key_as_the_database_holds_it(kitchen, table, row, node):
    assert _run(open_explorer(kitchen, table, row=row))["ok"] is True
    assert _run(remote.next_message(kitchen, 1.0)) == _event(table, None, node)


# req: explorer, agent, graph, no graph
# req: explorer, agent, graph, no row
@pytest.mark.parametrize(
    ("args", "message"),
    [
        ({"table": "notes", "view": "graph"}, '"notes" has no graph view: it needs a primary key'),
        ({"table": "tags", "row": 1}, '"tags" has no graph view: it needs a primary key'),
        ({"table": "tags", "aggregate": True}, '"tags" has no graph view: it needs a primary key'),
        ({"row": 2}, "`view`, `row` and `aggregate` need a `table`"),
        ({"view": "graph"}, "`view`, `row` and `aggregate` need a `table`"),
        ({"table": "chefs", "row": 99}, 'no row "99" in chefs'),
        ({"table": "dishes", "row": "Soup"}, "`row` needs a value for each primary key column of dishes: code, ed"),
    ],
)
def test_open_explorer_refuses_a_graph_it_cannot_draw(kitchen, args, message):
    out = _run(open_explorer(kitchen, **args))
    assert out["ok"] is False and out["message"].startswith(message), out
    assert _run(remote.next_message(kitchen, 0.1)) is None


# req: explorer, agent, graph, no row
def test_new_explorer_passes_the_row_on_and_a_refusal_leaves_no_tab(kitchen, request):
    name = request.node.name
    assert _run(new_explorer("marco", name, table="chefs", view="graph", row=2, aggregate=True))["ok"] is True
    out = _run(new_explorer("nobody", name, table="chefs", view="graph", row=99))
    assert out["message"] == 'no row "99" in chefs' and "session_id" not in out


# req: explorer, agent, graph, neo4j, node id
# req: explorer, agent, graph, no row
def test_open_explorer_takes_a_node_id_on_a_neo4j_label(monkeypatch, request):
    def lookup(node):
        return f"MATCH (n:`Chef`) WHERE (elementId(n) = '{node}') RETURN n"

    marco = neo4j.graph.Node(neo4j.graph.Graph(), "4:db:2", 2, ["Chef"], {"name": "Marco"})
    fake_bolt(monkeypatch, {lookup("4:db:2"): (["n"], [[marco]]), lookup("it\\'s"): (["n"], [])})

    async def labels(sid):
        return {"ok": True, "tables": [{"name": "Chef", "query": browse_query("Chef")}]}

    async def one_db(conn_type, config, limit=1000, current=None):
        return DatabasesResult(["neo4j"]), None

    monkeypatch.setattr(connect, "_list_databases", one_db)
    monkeypatch.setattr(mcp_server, "list_tables", labels)
    sid = remote.register(_connected_session(request.node.name, Neo4jConfig("h", 7687, "", ""), "neo4j"))
    try:
        assert _run(connect.select_database(sid, "neo4j"))["ok"]
        assert _run(open_explorer(sid, "Chef", view="graph", row="4:db:2"))["ok"] is True
        assert _run(remote.next_message(sid, 1.0)) == _event("Chef", "graph", "4:db:2")
        assert _run(open_explorer(sid, "Chef", row="it's"))["message"] == 'no node "it\'s" in Chef'
        assert _run(open_explorer(sid, "Chef", row=["a", "b"]))["message"] == "`row` is one node id on a Neo4j label"
        assert _run(remote.next_message(sid, 0.1)) is None
    finally:
        remote.unregister(sid)
