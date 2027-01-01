"""result_graph: which columns of a result make its nodes and links."""

from __future__ import annotations

from queryview.drivers.rowgraph import Catalog, Fk, Source, result_graph

_CATALOG: Catalog = (
    {
        "authors": [("id", "integer")],
        "books": [("id", "integer")],
        "staff": [("id", "integer")],
        "orders": [("region", "text"), ("no", "integer")],
        "lines": [("id", "integer")],
    },
    [
        Fk("books_author", "books", ["author_id"], "authors", ["id"]),
        Fk("staff_boss", "staff", ["boss_id"], "staff", ["id"]),
        Fk("lines_order", "lines", ["region", "order_no"], "orders", ["region", "no"]),
    ],
)


def _graph(*columns):
    graph = result_graph([c and Source(*c) for c in columns], _CATALOG)
    return graph or {}


# req: scripts, sql graph, plan
def test_a_join_is_two_nodes_and_a_link():
    assert _graph((1, "books", "id"), None, (1, "books", "author_id"), (2, "authors", "id")) == {
        "nodes": [
            {"table": "books", "key": [0], "columns": [("id", 0), ("author_id", 2)]},
            {"table": "authors", "key": [3], "columns": [("id", 3)]},
        ],
        "links": [{"type": "books_author", "start": 0, "end": 1, "on": [[2, 3]]}],
    }


# req: scripts, sql graph, plan
def test_a_composite_key_is_needed_whole():
    line = [(1, "lines", c) for c in ("id", "region", "order_no")]
    g = _graph(*line, (2, "orders", "no"), (2, "orders", "region"))
    assert g["nodes"][1]["key"] == [4, 3]
    assert g["links"][0]["on"] == [[1, 4], [2, 3]]
    assert [n["table"] for n in _graph(*line, (2, "orders", "no"))["nodes"]] == ["lines"]


# req: scripts, sql graph, plan, self join
def test_a_self_join_is_two_nodes_linked_by_their_columns():
    g = _graph((1, "staff", "id"), (1, "staff", "boss_id"), (2, "staff", "id"))
    assert [n["key"] for n in g["nodes"]] == [[0], [2]]
    assert {"type": "staff_boss", "start": 0, "end": 1, "on": [[1, 2]]} in g["links"]


def test_no_whole_key_is_no_graph():
    assert _graph((1, "books", "author_id"), None) == {}
    assert _graph((1, "unkeyed", "id")) == {}
