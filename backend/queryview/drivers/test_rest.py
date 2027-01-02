"""REST driver, against the live mock API `rest_mock` (the `rest` fixture)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from queryview.drivers import http_api, rest_mock
from queryview.drivers.base import DatabasesResult, Err, FieldsResult, RowsResult, TablesResult, TextResult
from queryview.drivers.rest import RestConfig, RestDriver, parse_rest_config, rows_from

D = RestDriver()


def _run(coro):
    return asyncio.run(coro)


def _cfg(rest: str, endpoints: str = "/items", **kwargs) -> RestConfig:
    return RestConfig(base_url=rest + "/v1", endpoints=endpoints, **kwargs)


def _ask(rest: str, query: str, limit: int = 100, offset: int = 0, order_by=None, **kwargs) -> RowsResult | Err:
    return _run(D.run_query(_cfg(rest, **kwargs), query, None, limit, offset, order_by))


def _rows(rest: str, query: str, limit: int = 100, offset: int = 0, order_by=None) -> list[dict[str, Any]]:
    r = _ask(rest, query, limit, offset, order_by)
    assert isinstance(r, RowsResult), r
    return [dict(zip([c.name for c in r.rows.meta], row, strict=True)) for row in r.rows.data]


def _ids(rows: list[dict[str, Any]]) -> list[int]:
    return [r["id"] for r in rows]


def _error(rest: str, query: str) -> str:
    r = _ask(rest, query)
    assert isinstance(r, Err), r
    return r.message


# req: query, rest, request, refused
@pytest.mark.parametrize(
    "text, error",
    [
        ("POST /items", "only GET runs here"),
        ("GET http://x.example.internal/a", "start the path with one /"),
        ("GET //x.example.internal/a", "start the path with one /"),
        ("GET items", "start the path with one /"),
        ("GET /a/../b", "'..' is not allowed"),
        ("GET /a/%2e%2E/b", "'..' is not allowed"),
        ("GET /a/..%2Fb", "'..' is not allowed"),
        ("GET /a\nGET /b", "one request at a time"),
        ("# only a comment", "one request at a time"),
        ("GET", "start the path with one /"),
    ],
)
def test_a_bad_request_line_is_refused_before_it_is_sent(rest, text, error):
    assert error in _error(rest, text)
    assert rest_mock.HITS == []


# req: query, rest, request, unfilled
@pytest.mark.parametrize("text", ["GET /things/{id}", "GET /things?search={id}"])
def test_an_unfilled_parameter_is_named(rest, text):
    assert "fill in {id}" in _error(rest, text)
    assert rest_mock.HITS == []


# req: query, rest, request, as written
def test_the_request_reaches_the_api_as_written(rest):
    (row,) = _rows(rest, "# a comment\n\nGET /echo?q=a%26b%2Fc%3Bd%23%C3%A9&$top=10&l=%24limit&t=a$limit")
    assert (row["q"], row["$top"], row["l"], row["t"]) == ("a&b/c;d#é", "10", "$limit", "a$limit")
    (row,) = _rows(rest, "GET /echo/x%2Fy?q=a#b")
    assert (row["path"], row["q"]) == ("/v1/echo/x%2Fy", "a#b")


# req: query, rest, rows, list
# req: query, rest, rows, single
# req: query, rest, rows, envelope
# req: query, rest, rows, empty
# req: query, rest, rows, other
@pytest.mark.parametrize(
    "answer, rows",
    [
        ([{"a": 1}, {"a": 2}], [[1], [2]]),
        ({"id": 7, "owners": [{"name": "x"}]}, [[7, [{"name": "x"}]]]),
        ({"message": {"items": [{"a": 1}]}}, [[1]]),
        ({"data": {"id": 7, "owners": [{"name": "x"}]}}, [[{"id": 7, "owners": [{"name": "x"}]}]]),
        ({"count": 0, "results": []}, []),
        ({"message": {"total-results": 0, "items": []}}, []),
        ({"totalResults": 0, "startIndex": 0, "vulnerabilities": []}, []),
        ({"object": "list", "data": [], "has_more": False, "url": "/v1/x"}, []),
        ({"type": "FeatureCollection", "features": [], "title": "none"}, []),
        ([], []),
        ({"name": "x", "tags": []}, [["x", []]]),
        ({"country": "x", "discount": 1, "homepage": "u", "tags": []}, [["x", 1, "u", []]]),
        ([{"page": 1}, [{"a": 1}]], [[[{"page": 1}, [{"a": 1}]]]]),
        ([1, 2], [[[1, 2]]]),
        (5, [[5]]),
        ({}, [[]]),
    ],
)
def test_rows_from(answer, rows):
    assert rows_from(answer).data == rows


# req: query, rest, paging, variables
def test_paging_variables_are_filled_from_the_page(rest):
    assert _ids(_rows(rest, "GET /items?page=$page&per_page=$limit", 100, 200)) == list(range(201, 251))
    assert rest_mock.HITS[-1].path == "/v1/items?page=3&per_page=100"
    assert _ids(_rows(rest, "GET /things?limit=$limit&offset=$offset", 10, 20)) == list(range(21, 31))


# req: query, rest, paging, answer
def test_a_request_without_a_start_is_paged_on_the_answer(rest):
    assert _ids(_rows(rest, "GET /plain", 100, 200)) == list(range(201, 251))
    assert _rows(rest, "GET /plain", 100, 300) == []
    assert _ids(_rows(rest, "GET /items?per_page=$limit", 10, 20)) == list(range(21, 31))
    desc = [{"name": "id", "dir": "DESC"}]
    assert _ids(_rows(rest, "GET /plain", 2, 0, desc)) == [250, 249]


# req: query, rest, error, status
def test_a_status_shows_with_when_to_try_again(rest):
    assert _error(rest, "GET /things/999") == 'HTTP 404: {"detail":"no such thing"}'
    assert _error(rest, "GET /busy") == 'HTTP 429: {"detail":"slow down"} Try again in 30 seconds.'


# req: query, rest, error, redirect
def test_a_redirect_is_not_followed(rest):
    assert _error(rest, "GET /moved") == f"HTTP 302: the API moved this to {rest_mock.MOVED_TO}"
    assert len(rest_mock.HITS) == 1


# req: query, rest, error, not json
@pytest.mark.parametrize("path", ["/html", "/nothing"])
def test_an_answer_that_is_not_json_says_so(rest, path):
    assert _error(rest, f"GET {path}") == "the answer is not JSON"


# req: query, rest, error, size
def test_an_oversized_answer_is_abandoned(rest, monkeypatch):
    monkeypatch.setattr(http_api, "MAX_RESPONSE_BYTES", 200)
    assert _error(rest, "GET /plain").startswith("response over")


# req: connect, rest, config, signed in
def test_the_secret_or_the_token_is_sent(rest):
    http_api.TOKENS.clear()
    assert isinstance(_ask(rest, "GET /secure"), Err)
    assert isinstance(_ask(rest, "GET /secure", header="X-Api-Key", password="k1"), RowsResult)
    oauth = {"token_url": rest + "/token", "client_id": "qv", "password": "s3cret"}
    assert isinstance(_ask(rest, "GET /secure", **oauth), RowsResult)


# req: connect, rest, config, refused
@pytest.mark.parametrize(
    "body, error",
    [
        ({}, "schema URL or base URL required"),
        ({"base_url": "ftp://x"}, "valid base URL required"),
        ({"base_url": "http://x?a=1", "endpoints": "/a"}, "valid base URL required"),
        ({"schema_url": "x"}, "valid schema URL required"),
        ({"base_url": "http://x", "token_url": "x", "endpoints": "/a"}, "valid token URL required"),
        ({"base_url": "http://x", "endpoints": " \n"}, "list at least one endpoint"),
        ({"base_url": "http://x", "endpoints": "/a\nb"}, "endpoint 'b': start the path with one /"),
        ({"base_url": "http://x", "endpoints": "/a?page=$page\n/a"}, "endpoint '/a' is listed twice"),
        ({"base_url": "http://x", "endpoints": "/a", "read_only": "yes"}, "read_only must be true or false"),
    ],
)
def test_a_bad_config_is_refused(body, error):
    assert parse_rest_config(body) == (None, error)


# req: connect, rest, config, checked
def test_connecting_fetches_the_first_endpoint_that_needs_nothing(rest):
    assert _run(D.list_databases(_cfg(rest, "/things/{id}\n/items?per_page=$limit"))) == DatabasesResult([])
    assert [h.path for h in rest_mock.HITS] == ["/v1/items?per_page=1"]
    assert _run(D.test(_cfg(rest, "/busy")))["ok"] is False
    assert _run(D.test(_cfg(rest, "/things/{id}")))["ok"] is True  # the base URL's 404 is an answer
    assert _run(D.test(RestConfig(base_url="http://127.0.0.1:1", endpoints="/things/{id}")))["ok"] is False


# req: explorer, rest, endpoints, typed
def test_typed_endpoints_are_the_tables(rest):
    r = _run(D.list_tables(_cfg(rest, "/things/{id}?in={shop}\n\n /items?sort=name&page=$page&per_page=$limit "), None))
    assert isinstance(r, TablesResult)
    path = {"in": "path", "type": "string", "required": True, "options": None, "many": None}
    unknown = {"rows": None, "bytes": None, "max_limit": None}
    assert r.tables == [
        {
            "name": "/items?sort=name",
            "query": "GET /items?sort=name&page=$page&per_page=$limit",
            "params": [],
            "paging": "page",
            **unknown,
        },
        {
            "name": "/things/{id}?in={shop}",
            "query": "GET /things/{id}?in={shop}",
            "params": [{"name": "id", **path}, {"name": "shop", **path}],
            "paging": None,
            **unknown,
        },
    ]


# req: scripts, rest, get only
def test_a_script_runs_requests_and_refuses_anything_else(rest):
    ok, refused = _run(D.execute_script(_cfg(rest), "# first\nGET /things/7;\nPOST /items; GET /items", None))
    assert ok.ok and ok.rows and ok.rows.data[0][0] == 7
    assert not refused.ok and "only GET runs here" in refused.message


# req: scripts, rest, limit
def test_a_script_fills_the_limit_with_the_row_cap(rest):
    (r,) = _run(D.execute_script(_cfg(rest), "GET /items?page=$page&per_page=$limit", None))
    assert rest_mock.HITS[-1].path == "/v1/items?page=1&per_page=100"
    assert r.rows and len(r.rows.data) == 100 and r.truncated
    (r,) = _run(D.execute_script(_cfg(rest), "GET /things?limit=$limit", None))
    assert r.rows and len(r.rows.data) == 50 and not r.truncated


def test_csv_describe_and_run_sql_read_the_same_rows(rest):
    csv = _run(D.export_csv(_cfg(rest), "GET /things/1", None, 10, 0, None))
    assert isinstance(csv, TextResult) and csv.text.splitlines()[1].startswith('1,item-001,"[""odd""]"')
    fields = _run(D.describe_query(_cfg(rest), "GET /items?per_page=$limit", None))
    assert isinstance(fields, FieldsResult) and fields.fields[0] == {"name": "id", "type": "Integer"}
    r = _run(D.run_sql(_cfg(rest), "GET /items?per_page=$limit", None, 7))
    assert isinstance(r, RowsResult) and len(r.rows.data) == 7
