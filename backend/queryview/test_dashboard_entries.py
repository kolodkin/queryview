"""dashboard_entries: the entry shapes, the strict and lenient checks, and the one-kind rule."""

from __future__ import annotations

import pytest

from queryview.dashboard_entries import (
    clean_queries,
    entry_connection,
    entry_query,
    has_line,
    is_federated,
    queries_error,
    upgrade,
)

ORDERS = {"connection": "warehouse", "query": "SELECT 1"}


# req: dashboard, federated, entry, checked
def test_a_string_and_a_map_are_both_entries():
    assert queries_error({"sales": "SELECT 1", "orders": ORDERS, "blank": ""}) is None
    assert entry_query("SELECT 1") == entry_query(ORDERS) == "SELECT 1"
    assert entry_connection("SELECT 1") is None
    assert entry_connection(ORDERS) == ("warehouse", None)
    assert entry_connection({**ORDERS, "database": "reporting"}) == ("warehouse", "reporting")


# req: dashboard, federated, entry, checked
@pytest.mark.parametrize(
    "entry, why",
    [
        ({"connection": "warehouse"}, "query must be a non-empty string"),
        ({"connection": "warehouse", "sql": "SELECT 1"}, "sql is now query"),
        ({"connection": "warehouse", "query": " "}, "query must be a non-empty string"),
        ({"query": "SELECT 1"}, "connection must be a non-empty string"),
        ({**ORDERS, "connection": 5}, "connection must be a non-empty string"),
        ({**ORDERS, "database": ""}, "database must be a non-empty string"),
        ({**ORDERS, "limit": 5}, "unknown key 'limit'"),
    ],
)
def test_a_malformed_map_is_named(entry, why):
    assert queries_error({"orders": entry}) == f"query 'orders': {why}"


@pytest.mark.parametrize("raw", [None, [], {"q": 5}, {"q": ["SELECT 1"]}, {5: "SELECT 1"}])
def test_anything_else_is_not_a_queries_map(raw):
    assert queries_error(raw) == "queries must be a {name: SQL} map"


# req: dashboard, federated, mixed, body
def test_a_dashboard_is_one_kind():
    assert is_federated({"orders": ORDERS}, [{"name": "r", "options_query": "SELECT r", "connection": "warehouse"}])
    assert not is_federated({"sales": "SELECT 1"}, [{"name": "r", "options_query": "SELECT r"}])
    assert not is_federated({}, [{"name": "r", "options": ["a"]}])
    for queries, params in [
        ({"sales": "SELECT 1", "orders": ORDERS}, []),
        ({"orders": ORDERS}, [{"name": "r", "options_query": "SELECT r"}]),
        ({"sales": "SELECT 1"}, [{"name": "r", "options_query": "SELECT r", "connection": "warehouse"}]),
    ]:
        with pytest.raises(ValueError, match="names a connection, or none does"):
            is_federated(queries, params)


def test_cleaning_keeps_what_can_run():
    raw = {"sales": "SELECT 1", "blank": " ", "orders": ORDERS, "bad": {"query": "SELECT 1"}, "n": 5, "": "SELECT 1"}
    assert clean_queries(raw) == {"sales": "SELECT 1", "orders": ORDERS}
    assert clean_queries("nope") == {}


def test_upgrade_renames_only_the_old_keys():
    queries = {"a": "SELECT 1", "b": {"connection": "warehouse", "sql": "SELECT 2"}, "c": {"sql": "x", "query": "y"}}
    params = [{"name": "p", "options_sql": "SELECT r"}, {"name": "q", "options": [1]}, "junk"]
    assert upgrade(queries, params) == (
        {"a": "SELECT 1", "b": {"connection": "warehouse", "query": "SELECT 2"}, "c": {"sql": "x", "query": "y"}},
        [{"name": "p", "options_query": "SELECT r"}, {"name": "q", "options": [1]}, "junk"],
    )
    assert upgrade(None, None) == (None, None)


# req: dashboard, skip, line, compare
@pytest.mark.parametrize(
    "value, text, hit",
    [
        ("eastgate\nnorthwind\n", "northwind", True),
        ("  Northwind  \neastgate", "northwind", True),  # spaces and case
        ("eastgate\n\n\nnorthwind", "NORTHWIND", True),  # empty lines
        ("", "northwind", False),
        ("\n  \n", "", False),  # a blank line is no tenant
        ("acmecorp", "acme", False),  # part of another name
        ("acme\nacmecorp", "acme", True),
    ],
)
def test_has_line(value, text, hit):
    assert has_line(value, text) is hit


# req: dashboard, federated, entry, checked
# req: dashboard, skip, undeclared, refused
def test_on_error_and_when_are_entry_keys():
    when = {"param": "workspace.tenants", "has_line": "northwind"}
    params = [{"name": "workspace.tenants", "kind": "text"}]
    assert queries_error({"orders": {**ORDERS, "on_error": "report", "when": when}}, params) is None
    for extra, why in (
        ({"on_error": "ignore"}, "on_error must be 'report'"),
        ({"when": "northwind"}, "when must be a map"),
        ({"when": {"param": "p"}}, "when.has_line must be a non-empty string"),
        ({"when": {**when, "x": 1}}, "unknown key 'x'"),
    ):
        assert queries_error({"orders": {**ORDERS, **extra}}, params) == f"query 'orders': {why}"
    q = {"orders": {**ORDERS, "when": when}}
    assert queries_error(q, []) == "query 'orders': when names undeclared param 'workspace.tenants'"
    assert clean_queries(q, []) == {}  # lenient: dropped, never run unguarded
    assert clean_queries(q, [{"name": ["workspace.tenants"]}]) == {}  # a malformed name is no match
