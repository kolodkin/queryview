"""GraphQL driver, against the live mock server `graphql_mock` (the `gql` fixture)."""

from __future__ import annotations

import asyncio
import base64

import httpx
import pytest

from queryview.drivers import graphql, graphql_mock, http_api
from queryview.drivers.base import (
    DatabasesResult,
    Err,
    FieldsResult,
    RowsResult,
    TablesResult,
    TextResult,
    page_cursor,
)
from queryview.drivers.graphql import GraphqlConfig, GraphqlDriver, operation_refusal, parse_graphql_config, rows_of

D = GraphqlDriver()
CONNECTION = """query($first: Int, $after: String) {
  itemsConnection(first: $first, after: $after) { pageInfo { endCursor hasNextPage } edges { node { id } } }
}"""


def _run(coro):
    return asyncio.run(coro)


def _cfg(gql: str, path: str = "/graphql", **kwargs) -> GraphqlConfig:
    return GraphqlConfig(gql + path, **kwargs)


def _page(gql: str, query: str, limit: int = 100, offset: int = 0, order_by=None, cursor=None) -> RowsResult:
    async def go():
        page_cursor.set(cursor)
        return await D.run_query(_cfg(gql), query, None, limit, offset, order_by)

    r = _run(go())
    assert isinstance(r, RowsResult), r
    return r


def _ids(r: RowsResult) -> list[str]:
    return [row[0] for row in r.rows.data]


def _span(first: int, last: int) -> list[str]:
    return [str(n) for n in range(first, last + 1)]


# req: query, graphql, rows, list
# req: query, graphql, rows, columns
# req: query, graphql, rows, types
# req: query, graphql, rows, nested
def test_a_list_of_objects_is_a_row_per_item(gql):
    rows = _page(gql, "{ items { id name price tags owner { name } } }").rows
    assert [c.name for c in rows.meta] == ["id", "name", "price", "tags", "owner"]
    assert [c.type for c in rows.meta] == ["String", "String", "Float", "List", "Map"]
    assert len(rows.data) == 3
    assert rows.data[0] == ["1", "item-001", 1.0, ["odd"], {"name": "owner-1"}]


# req: query, graphql, rows, list
def test_a_wrapped_list_is_found(gql):
    rows = _page(gql, "{ itemPage(perPage: 2) { info { count } results { id } } }").rows
    assert [c.name for c in rows.meta] == ["id"] and rows.data == [["1"], ["2"]]


# req: query, graphql, rows, edges
def test_relay_edges_are_a_row_per_node(gql):
    q = "{ itemsConnection(first: 2) { pageInfo { endCursor hasNextPage } edges { node { id } } } }"
    assert _page(gql, q).rows.data == [["1"], ["2"]]


# req: query, graphql, rows, single
def test_a_response_with_no_list_is_one_row(gql):
    rows = _page(gql, "{ shop { name open } }").rows
    assert [c._asdict() for c in rows.meta] == [{"name": "shop", "type": "Map"}]
    assert rows.data == [[{"name": "corner", "open": True}]]


# req: query, graphql, rows, list
def test_rows_of_edge_cases():
    assert rows_of({"a": 1}) == (None, None)
    assert rows_of({"a": {"b": []}}) == ([], None)
    assert rows_of({"tags": ["x"], "deep": {"list": [{"k": 1}]}}) == ([{"k": 1}], None)
    # An edge without a node stays an edge.
    assert rows_of({"edges": [{"node": None}]})[0] == [{"node": None}]


# req: query, graphql, rows, nested
def test_csv_writes_nested_values_as_json(gql):
    r = _run(D.export_csv(_cfg(gql), "{ items { id tags } }", None, 100, 0, None))
    assert isinstance(r, TextResult)
    assert r.text == 'id,tags\n1,"[""odd""]"\n2,"[""even""]"\n3,"[""odd""]"'


# req: query, graphql, rows, describe
def test_describe_names_columns_from_one_row(gql):
    r = _run(D.describe_query(_cfg(gql), "{ items { id price } }", None))
    assert isinstance(r, FieldsResult)
    assert r.fields == [{"name": "id", "type": "String"}, {"name": "price", "type": "Float"}]


# req: connect, graphql, header, sent
def test_the_secret_is_sent_in_the_named_header(gql):
    ok = _run(D.test(_cfg(gql, "/secure", header="X-Api-Key", password="k1")))
    assert ok == {"ok": True, "message": "Connected — __typename returned Query"}
    assert _run(D.test(_cfg(gql, "/secure", header="X-Api-Key")))["ok"] is False


# req: connect, graphql, url
# req: connect, graphql, header, sent
def test_parse_config():
    assert parse_graphql_config({"url": " http://h/g ", "header": " ", "password": " p "}) == (
        GraphqlConfig("http://h/g", "Authorization", " p "),
        None,
    )
    assert parse_graphql_config({"url": "h/g"}) == (None, "valid URL required")
    assert parse_graphql_config({}) == (None, "valid URL required")
    assert parse_graphql_config({"url": "http://h/g", "token_url": "x"})[0] is None


# req: query, graphql, error, errors
def test_errors_fail_the_request_even_beside_data(gql):
    for q in ("{ failing }", "{ failing shop { name } }"):
        r = _run(D.run_query(_cfg(gql), q, None, 10, 0, None))
        assert r == Err("GraphQLError: boom")


# req: query, graphql, error, not graphql
def test_a_response_that_is_not_graphql_shows_its_status(gql):
    r = _run(D.run_query(_cfg(gql, "/token"), "{ shop { name } }", None, 10, 0, None))
    assert isinstance(r, Err) and r.message.startswith("HTTP "), r
    r = _run(D.run_query(_cfg(gql, "/nowhere"), "{ shop { name } }", None, 10, 0, None))
    assert isinstance(r, Err) and r.message.startswith("HTTP 404: "), r


# req: query, graphql, size, abandoned
def test_an_oversized_response_is_abandoned(gql, monkeypatch):
    monkeypatch.setattr(http_api, "MAX_RESPONSE_BYTES", 200)
    r = _run(D.run_query(_cfg(gql), "{ itemsPaged(limit: 250) { id name } }", None, 10, 0, None))
    assert isinstance(r, Err) and r.message.startswith("response over"), r


# req: query, graphql, read only, refused
def test_run_sql_refuses_a_mutation_before_sending(gql):
    r = _run(D.run_sql(_cfg(gql), 'mutation { addItem(name: "x") { id } }', None, 10))
    assert r == Err("refused: only a query runs here, not a mutation or subscription")
    assert _page(gql, "{ itemsPaged(limit: 250, offset: 250) { id } }").rows.data == []


# req: query, graphql, read only, refused
@pytest.mark.parametrize("method", ["run_query", "export_csv"])
def test_paged_reads_refuse_a_mutation(gql, method):
    r = _run(getattr(D, method)(_cfg(gql), 'mutation { addItem(name: "x") { id } }', None, 10, 0, None))
    assert isinstance(r, Err) and r.message.startswith("refused"), r


# req: query, graphql, read only, definition
def test_operation_refusal_reads_code_not_comments_or_strings():
    assert operation_refusal('# c\n mutation { addItem(name: "x") { id } }')
    assert operation_refusal('fragment F on Item { id } mutation { addItem(name: "x") { ...F } }')
    assert operation_refusal("subscription { ticks }")
    assert operation_refusal("{ items { name } } # mutation") is None
    assert operation_refusal('{ item(id: "mutation") { id } }') is None
    assert operation_refusal('{ item(id: """\nmutation\n""") { id } }') is None
    assert operation_refusal("{ shop { mutation } }") is None


# req: query, graphql, paging, variables
# req: query, graphql, paging, response, start
@pytest.mark.parametrize(
    "query",
    [
        "query($limit: Int, $offset: Int) { itemsPaged(limit: $limit, offset: $offset) { id } }",
        "query($page: Int, $perPage: Int) { itemPage(page: $page, perPage: $perPage) { results { id } } }",
        "{ itemsPaged(limit: 30) { id } }",  # no variables: paged on the response
        "query($limit: Int) { itemsPaged(limit: $limit) { id } }",  # a size but no start: also on the response
        "# $offset: not code\nquery Q($limit: Int) { itemsPaged(limit: $limit) { id } }",
    ],
)
def test_the_third_page_of_five(gql, query):
    assert _ids(_page(gql, query, limit=5, offset=10)) == _span(11, 15)


# req: query, graphql, paging, response, past the end
def test_a_page_past_the_last_row_is_empty(gql):
    assert _page(gql, "{ items { id } }", limit=5, offset=5).rows.data == []
    assert _page(gql, "{ shop { name } }", limit=5, offset=5).rows.data == []


# req: query, graphql, paging, cursor, next
def test_a_cursor_page_carries_the_next_cursor(gql):
    first = _page(gql, CONNECTION, limit=100)
    assert first.cursor_paged and first.next_cursor == base64.b64encode(b"cursor:99").decode()
    second = _page(gql, CONNECTION, limit=100, cursor=first.next_cursor)
    assert _ids(second)[0] == "101"
    third = _page(gql, CONNECTION, limit=100, cursor=second.next_cursor)
    assert _ids(third) == _span(201, 250) and third.cursor_paged and third.next_cursor is None


# req: query, graphql, paging, cursor, next
def test_no_page_info_or_no_rows_means_no_next_cursor(gql):
    bare = CONNECTION.replace("pageInfo { endCursor hasNextPage } ", "")
    assert _page(gql, bare).next_cursor is None
    past_the_end = base64.b64encode(b"cursor:249").decode()
    assert _page(gql, CONNECTION, cursor=past_the_end).next_cursor is None
    plain = _page(gql, "{ items { id } }")
    assert plain.cursor_paged is False and plain.next_cursor is None


# req: query, graphql, order, arrived
def test_order_by_sorts_the_rows_that_arrived(gql):
    desc = [{"name": "price", "dir": "DESC"}]
    assert _ids(_page(gql, "{ items { id price } }", order_by=desc)) == ["3", "2", "1"]
    # Paged on the response: sorted before the page is cut.
    assert _ids(_page(gql, "{ itemsPaged(limit: 250) { id price } }", limit=2, order_by=desc)) == ["250", "249"]
    # Paged by the API: only that page is sorted.
    q = "query($limit: Int, $offset: Int) { itemsPaged(limit: $limit, offset: $offset) { id price } }"
    assert _ids(_page(gql, q, limit=2, order_by=desc)) == ["2", "1"]


# req: query, graphql, order, nulls
def test_nulls_sort_last_both_ways():
    rows = graphql.to_rows({"l": [{"n": 2}, {"n": None}, {"n": 10}, {"n": 1}]})
    assert [r[0] for r in http_api.sort_rows(rows, [{"name": "n", "dir": "ASC"}]).data] == [1, 2, 10, None]
    assert [r[0] for r in http_api.sort_rows(rows, [{"name": "n", "dir": "DESC"}]).data] == [10, 2, 1, None]


def _oauth(gql: str, secret: str = "s3cret") -> GraphqlConfig:
    return _cfg(gql, "/secure", password=secret, token_url=gql + "/token", client_id="qv")


# req: connect, graphql, oauth, reused
def test_client_credentials_fetch_one_token_and_reuse_it(gql):
    http_api.TOKENS.clear()
    assert _run(D.test(_oauth(gql)))["ok"] is True
    for _ in range(2):
        assert isinstance(_run(D.run_query(_oauth(gql), "{ shop { name } }", None, 10, 0, None)), RowsResult)
    assert graphql_mock.issued == 1


# req: connect, graphql, oauth, 401
def test_a_401_fetches_a_fresh_token_once(gql):
    http_api.TOKENS.clear()
    assert _run(D.test(_oauth(gql)))["ok"] is True
    httpx.post(gql + "/revoke")
    assert isinstance(_run(D.run_query(_oauth(gql), "{ shop { name } }", None, 10, 0, None)), RowsResult)
    assert graphql_mock.issued == 2


# req: connect, graphql, oauth, failed
def test_a_refused_sign_in_names_the_status(gql):
    http_api.TOKENS.clear()
    r = _run(D.run_query(_oauth(gql, "wrong"), "{ shop { name } }", None, 10, 0, None))
    assert r == Err("token request failed: HTTP 401")


ITEM = "id name price tags"
BROWSE = {
    "itemPage": "query ($page: Int, $perPage: Int) { itemPage(page: $page, perPage: $perPage) "
    f"{{ info {{ count }} results {{ {ITEM} }} }} }}",
    "items": f"{{ items {{ {ITEM} }} }}",
    "itemsConnection": "query ($first: Int, $after: String) { itemsConnection(first: $first, after: $after) "
    f"{{ pageInfo {{ endCursor hasNextPage }} edges {{ node {{ {ITEM} }} }} }} }}",
    "itemsPaged": f"query ($limit: Int, $offset: Int) {{ itemsPaged(limit: $limit, offset: $offset) {{ {ITEM} }} }}",
    "itemsTake": f"query ($limit: Int, $offset: Int) {{ itemsTake(take: $limit, skip: $offset) {{ {ITEM} }} }}",
    "shop": "{ shop { name open } }",
}


# req: explorer, graphql, fields, left out
# req: explorer, graphql, rows, scalars
# req: explorer, graphql, rows, connection
# req: explorer, tables, estimates, drivers, graphql
def test_list_tables_lists_root_fields_with_their_browse_query(gql):
    r = _run(D.list_tables(_cfg(gql), None))
    assert isinstance(r, TablesResult)
    assert [(t["name"], t["query"]) for t in r.tables] == list(BROWSE.items())  # no `item`, no `failing`
    assert all(t["rows"] is None and t["bytes"] is None for t in r.tables)


# req: explorer, graphql, rows, paging
@pytest.mark.parametrize("name", sorted(BROWSE))
def test_every_browse_query_runs_and_pages(gql, name):
    cursor_paged = name == "itemsConnection"  # a cursor query has no page at an offset
    r = _page(gql, BROWSE[name], limit=5, offset=0 if cursor_paged else 5)
    assert r.cursor_paged is cursor_paged
    if name.startswith("item") and name not in ("items", "itemsConnection"):
        assert _ids(r) == _span(6, 10)


# req: explorer, graphql, refused, message
def test_refused_introspection_says_so_and_queries_still_run(gql):
    r = _run(D.list_tables(_cfg(gql, "/noschema"), None))
    assert r == Err(
        "the API refused introspection (GraphQLError: introspection is disabled): write the query on the Dashboard page"
    )
    assert isinstance(_run(D.run_query(_cfg(gql, "/noschema"), "{ shop { name } }", None, 10, 0, None)), RowsResult)


# req: explorer, graphql, fields, left out
# req: explorer, graphql, rows, paging
def test_a_required_paging_argument_is_filled_not_a_reason_to_hide_the_field():
    non_null_int = {"kind": "NON_NULL", "name": None, "ofType": {"kind": "SCALAR", "name": "Int", "ofType": None}}
    string = {"kind": "SCALAR", "name": "String", "ofType": None}
    field = {
        "name": "orders",
        "args": [
            {"name": "first", "defaultValue": None, "type": non_null_int},
            {"name": "after", "defaultValue": None, "type": string},
        ],
        "type": {"kind": "OBJECT", "name": "Order", "ofType": None},
    }
    types = {"Order": {"name": "Order", "fields": [{"name": "id", "args": [], "type": string}]}}
    assert graphql.browse_query(field, types, set()) == (
        "query ($first: Int!, $after: String) { orders(first: $first, after: $after) { id } }"
    )
    field["args"].append({"name": "region", "defaultValue": None, "type": non_null_int})
    assert graphql.browse_query(field, types, set()) is None


# req: explorer, graphql, fields, introspection
@pytest.mark.parametrize("path", ["/limited", "/cached"])
def test_list_tables_copes_with_a_complexity_limit_and_a_cached_schema(gql, path):
    r = _run(D.list_tables(_cfg(gql, path), None))
    assert isinstance(r, TablesResult)
    assert [(t["name"], t["query"]) for t in r.tables] == list(BROWSE.items())


# req: scripts, graphql, document, sent
# req: scripts, errors, stop, drivers
def test_a_script_runs_a_document_per_semicolon_and_stops_at_the_first_error(gql):
    script = 'mutation { addItem(name: "a; b") { name } }; { failing }; mutation { addItem(name: "c") { name } }'
    first, second = _run(D.execute_script(_cfg(gql), script, None))
    assert first.ok and first.sql == 'mutation { addItem(name: "a; b") { name } }'
    assert not second.ok and second.message == "GraphQLError: boom"
    assert len(graphql_mock.ITEMS) == 251  # the document after the failure was not sent


# req: scripts, graphql, mutation, result
def test_a_script_document_may_mutate_and_its_rows_are_capped(gql):
    script = 'mutation { addItem(name: "new; one") { id name } }'
    (r,) = _run(D.execute_script(_cfg(gql), script, None))
    assert r.ok and r.sql == script
    assert r.rows
    assert r.rows.data == [[{"id": "251", "name": "new; one"}]] and [c.name for c in r.rows.meta] == ["addItem"]
    (r,) = _run(D.execute_script(_cfg(gql), "{ itemsPaged(limit: 250) { id } }", None))
    assert r.rows
    assert len(r.rows.data) == 100 and r.truncated  # the script row cap


# req: connect, held, mutation
def test_a_mutation_is_sent_on_its_own_connection_not_the_shared_client(gql, monkeypatch):
    used = []
    shared = http_api.shared_client
    monkeypatch.setattr(http_api, "shared_client", lambda: used.append("shared") or shared())
    (r,) = _run(D.execute_script(_cfg(gql), 'mutation { addItem(name: "own") { id } }', None))
    assert r.ok and not used
    (r,) = _run(D.execute_script(_cfg(gql), "{ itemsPaged(limit: 1) { id } }", None))
    assert r.ok and used


# req: scripts, errors, stop, drivers
def test_a_failed_script_reports_the_error(gql):
    (r,) = _run(D.execute_script(_cfg(gql), "{ failing }", None))
    assert not r.ok and r.message == "GraphQLError: boom"


# req: query, graphql, read only, definition
def test_a_mutation_cannot_hide_behind_a_carriage_return_comment_or_an_escaped_block_quote(gql):
    hidden = '#\rmutation { addItem(name: "x") { id } }'
    assert _run(D.run_sql(_cfg(gql), hidden, None, 10)) == graphql._REFUSED
    assert len(graphql_mock.ITEMS) == 250  # nothing was sent
    assert operation_refusal('fragment F on Item { name(x: """ \\""" """) } mutation { addItem(name: "x") { ...F } }')


# req: query, graphql, read only, definition
@pytest.mark.parametrize(
    "query",
    [
        "query mutation { items { id } }",
        "query ($mutation: String) { item(id: $mutation) { id } }",
        "fragment subscription on Item { id } { items { ...subscription } }",
        "query @mutation { items { id } }",
    ],
)
def test_the_word_is_an_operation_only_where_a_definition_starts(query):
    assert operation_refusal(query) is None


# req: connect, graphql, oauth, own secret
def test_a_token_is_not_reused_for_another_secret(gql):
    http_api.TOKENS.clear()
    assert _run(D.test(_oauth(gql)))["ok"] is True
    assert _run(D.test(_oauth(gql, "wrong"))) == {"ok": False, "message": "token request failed: HTTP 401"}


# req: query, graphql, paging, cursor, offset
def test_a_cursor_query_asked_for_an_offset_says_it_cannot_instead_of_repeating_page_one(gql):
    r = _run(D.run_query(_cfg(gql), CONNECTION, None, 100, 100, None))
    assert r == Err("a query paged by cursor ($after) has no page at an offset: only its first page shows here")


# req: query, graphql, rows, list
# req: query, graphql, rows, empty
def test_rows_are_the_first_list_that_holds_objects():
    assert rows_of({"warnings": [], "items": [{"id": 1}]})[0] == [{"id": 1}]
    # An empty list beside a value is that object's field, not an empty result.
    assert graphql.to_rows({"viewer": {"name": "ann", "roles": []}}).data == [[{"name": "ann", "roles": []}]]
    # Only a Relay `edges` list is unwrapped: a field that happens to be called `node` is a column.
    assert rows_of({"links": [{"id": 1, "node": {"x": 2}}]})[0] == [{"id": 1, "node": {"x": 2}}]
    assert rows_of({"c": {"edges": [{"cursor": "a", "node": {"x": 2}}]}})[0] == [{"x": 2}]


# req: query, graphql, order, arrived
def test_a_sorted_query_with_only_a_size_variable_still_pages(gql):
    q = "query ($limit: Int) { itemsPaged(limit: $limit) { id } }"
    order = [{"name": "id", "dir": "DESC"}]
    assert _ids(_page(gql, q, limit=100, offset=100, order_by=order)) == _span(101, 200)[::-1]


# req: query, graphql, paging, cursor, text
def test_a_cursor_that_is_not_a_string_is_passed_on_as_one(monkeypatch):
    async def post(*_):
        return {"c": {"pageInfo": {"endCursor": 7, "hasNextPage": True}, "nodes": [{"id": 1}]}}

    monkeypatch.setattr(graphql, "post", post)
    q = "query ($after: String) { c(after: $after) { nodes { id } } }"
    r = _run(D.run_query(GraphqlConfig("http://example.internal"), q, None, 10, 0, None))
    assert isinstance(r, RowsResult) and r.next_cursor == "7"


# req: query, graphql, rows, empty
def test_an_empty_page_is_not_filled_from_another_list():
    data = {"search": {"pageInfo": {"hasNextPage": False}, "edges": [], "facets": [{"name": "a", "count": 1}]}}
    assert rows_of(data)[0] == []


# req: query, graphql, error, connect
def test_connecting_to_an_endpoint_that_does_not_answer_fails(gql):
    assert _run(D.list_databases(_cfg(gql, "/nowhere"))) == Err("HTTP 404: " + '{"detail":"Not Found"}')
    assert _run(D.list_databases(_cfg(gql))) == DatabasesResult([])


# req: query, graphql, paging, declared
def test_a_variable_is_declared_where_a_colon_follows_it():
    q = 'query ($limit: Int = 5, $where: In = {a: "$offset:"}) { f(limit: $limit, w: {k: $page}, l: [$after]) { id } }'
    assert graphql.declared_variables(q) == {"limit", "where"}


# req: scripts, graphql, read only
def test_a_read_only_connection_refuses_a_mutation_in_a_script(gql):
    script = '{ shop { name } }; mutation { addItem(name: "x") { id } }'
    first, second = _run(D.execute_script(_cfg(gql, read_only=True), script, None))
    assert first.ok and not second.ok and second.message == graphql._REFUSED.message
    assert len(graphql_mock.ITEMS) == 250
