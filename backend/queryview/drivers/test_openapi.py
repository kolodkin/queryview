"""Reading a schema document, no network: small invented schemas."""

from __future__ import annotations

import json
from typing import Any

import pytest
import yaml

from queryview.drivers.http_api import ApiError
from queryview.drivers.openapi import Schema, parse_schema

URL = "https://api.example.internal/docs/schema.json"
OK: dict[str, Any] = {"200": {"description": "ok", "content": {"application/json": {}}}}


def _q(name: str, **schema: Any) -> dict[str, Any]:
    return {"name": name, "in": "query", "schema": {"type": "string", **schema}}


def _v3(paths: dict[str, Any], **top: Any) -> bytes:
    return json.dumps({"openapi": "3.0.3", "paths": paths, **top}).encode()


def _v2(paths: dict[str, Any], **top: Any) -> bytes:
    return json.dumps({"swagger": "2.0", "paths": paths, **top}).encode()


def _get(*parameters: dict[str, Any], **operation: Any) -> dict[str, Any]:
    return {"get": {"parameters": list(parameters), "responses": OK, **operation}}


def _only(body: bytes) -> dict[str, Any]:
    (table,) = parse_schema(body, URL).tables
    return table


def _param(*parameters: dict[str, Any], **top: Any) -> dict[str, Any]:
    (p,) = _only(_v3({"/a": _get(*parameters)}, **top))["params"]
    return p


# req: connect, rest, schema, base url
@pytest.mark.parametrize(
    "body, base",
    [
        (_v3({}, servers=[{"url": "https://x.example.internal/v1/"}]), "https://x.example.internal/v1"),
        (_v3({}, servers=[{"url": "/api/v3"}]), "https://api.example.internal/api/v3"),
        (_v3({}), "https://api.example.internal"),
        (_v3({}, servers=[]), "https://api.example.internal"),
        (
            _v3({}, servers=[{"url": "https://{region}.example.internal", "variables": {"region": {"default": "eu"}}}]),
            "https://eu.example.internal",
        ),
        (
            _v2({}, host="x.example.internal", basePath="/v2", schemes=["http", "https"]),
            "https://x.example.internal/v2",
        ),
        (_v2({}, host="x.example.internal", schemes=["http"]), "http://x.example.internal"),
        (_v2({}, basePath="/v2"), "https://api.example.internal/v2"),
    ],
)
def test_the_base_url(body, base):
    assert parse_schema(body, URL).base_url == base


# req: explorer, rest, endpoints, schema
@pytest.mark.parametrize("make", [_v3, _v2])
def test_only_readable_gets_are_listed(make):
    header = {"name": "X-Shop", "in": "header", "required": True, "type": "string", "schema": {"type": "string"}}
    csv = {"200": {"description": "ok", "content": {"text/csv": {}}}}
    paths = {
        "/b": _get(),
        "/a": {**_get(), "post": {"responses": OK}},
        "/write": {"post": {"responses": OK}},
        "/header": _get(header),
        "/optional": _get({**header, "required": False}),
        "/csv": _get(responses=csv, produces=["text/csv"]),
        "/undescribed": _get(responses={"200": {"description": "ok"}}),
        "/problem": _get(responses={"200": {"description": "ok", "content": {"application/hal+json": {}}}}),
    }
    names = [t["name"] for t in parse_schema(make(paths), URL).tables]
    assert names == ["/a", "/b", "/optional", "/problem", "/undescribed"]


def test_an_operation_s_parameter_replaces_its_path_s():
    path = {"/a": {"parameters": [_q("x"), _q("y")], **_get(_q("x", type="integer"))}}
    assert [(p["name"], p["type"]) for p in _only(_v3(path))["params"]] == [("x", "integer"), ("y", "string")]


# req: explorer, rest, endpoints, paging
# req: explorer, rest, endpoints, cursor
@pytest.mark.parametrize(
    "names, query, paging",
    [
        (["page", "per_page"], "?page=$page&per_page=$limit", "page"),
        (["Page", "pageSize"], "?Page=$page&pageSize=$limit", "page"),
        (["rows", "offset"], "?rows=$limit&offset=$offset", "offset"),
        (["limit", "skip"], "?limit=$limit&skip=$offset", "offset"),
        (["page", "offset", "limit"], "?page=$page&limit=$limit", "page"),
        (["limit"], "?limit=$limit", None),
        (["starting_after", "limit"], "?limit=$limit", "cursor"),
        (["cursor", "offset", "rows"], "?offset=$offset&rows=$limit", "offset"),
        ([], "", None),
    ],
)
def test_paging_parameters_are_filled_in_and_not_offered(names, query, paging):
    table = _only(_v3({"/a": _get(*(_q(n, type="integer") for n in names), _q("search"))}))
    assert (table["query"], table["paging"]) == (f"GET /a{query}", paging)
    offered = [p["name"] for p in table["params"]]
    assert offered == (["offset", "search"] if names == ["page", "offset", "limit"] else ["search"])


# req: explorer, rest, endpoints, cursor
def test_an_after_that_takes_a_date_is_offered():
    table = _only(_v3({"/a": _get(_q("after", format="date-time"), _q("limit", type="integer"))}))
    assert (table["paging"], [p["name"] for p in table["params"]]) == (None, ["after"])


# req: explorer, rest, endpoints, paging
def test_only_a_number_pages():
    """weather.gov's `start` is a date, and a `size` can be a shirt's."""
    start, size = _q("start", format="date-time"), _q("size", enum=["s", "m"])
    table = _only(_v3({"/a": _get(start, size, _q("limit", type=["integer", "null"]))}))
    assert (table["query"], table["paging"]) == ("GET /a?limit=$limit", None)
    assert [p["name"] for p in table["params"]] == ["start", "size"]
    assert _only(_v3({"/a": _get({"name": "offset", "in": "query"})}))["paging"] == "offset"  # type not given


def test_the_largest_page():
    size = _q("limit", type="integer", maximum=50)
    assert _only(_v3({"/a": _get(size)}))["max_limit"] == 50
    assert (
        _only(_v2({"/a": _get({"name": "limit", "in": "query", "type": "integer", "maximum": 50})}))["max_limit"] == 50
    )
    assert _only(_v3({"/a": _get(_q("limit", type="integer"))}))["max_limit"] is None


def test_a_path_parameter_is_required_even_when_undeclared():
    table = _only(_v3({"/a/{id}/{other}": _get({"name": "id", "in": "path", "schema": {"type": "integer"}})}))
    assert table["query"] == "GET /a/{id}/{other}"
    assert [(p["name"], p["in"], p["type"], p["required"]) for p in table["params"]] == [
        ("id", "path", "integer", True),
        ("other", "path", "string", True),
    ]


# req: explorer, rest, endpoints, parameters
@pytest.mark.parametrize(
    "schema, type_, options, many",
    [
        ({"type": "string", "enum": ["a", "b"]}, "string", ["a", "b"], None),
        ({"type": "integer", "enum": [1, 2]}, "integer", ["1", "2"], None),
        ({"type": "boolean"}, "boolean", ["true", "false"], None),
        ({"type": "string", "format": "date-time"}, "date-time", None, None),
        ({"type": ["string", "null"]}, "string", None, None),
        ({"anyOf": [{"type": "integer"}, {"type": "null"}]}, "integer", None, None),
        ({"type": "array", "items": {"type": "string", "enum": ["a"]}}, "string list", ["a"], "repeat"),
        ({}, "string", None, None),
    ],
)
def test_a_parameter_s_type(schema, type_, options, many):
    p = _param({"name": "x", "in": "query", "schema": schema})
    assert (p["type"], p["options"], p["many"]) == (type_, options, many)


# req: explorer, rest, endpoints, parameters
def test_how_a_list_is_sent():
    array = {"name": "x", "in": "query", "schema": {"type": "array", "items": {"type": "string"}}}
    assert _param({**array, "explode": False})["many"] == "comma"
    for given, many in (("multi", "repeat"), ("csv", "comma"), (None, "comma")):
        p = {"name": "x", "in": "query", "type": "array", "items": {"type": "string"}, "collectionFormat": given}
        assert _only(_v2({"/a": _get(p)}))["params"][0]["many"] == many


def test_references():
    shared = {"parameters": {"X": _q("x", type="integer"), "Loop": {"$ref": "#/components/parameters/Loop"}}}
    shared["schemas"] = {"Node": {"type": "object", "properties": {"child": {"$ref": "#/components/schemas/Node"}}}}
    body = _v3(
        {
            "/a": _get(
                {"$ref": "#/components/parameters/X"},
                {"$ref": "#/components/parameters/Loop"},
                {"$ref": "#/components/parameters/Missing"},
                {"$ref": "https://x.example.internal/p.json"},
                {"name": "node", "in": "query", "schema": {"$ref": "#/components/schemas/Node"}},
            )
        },
        components=shared,
    )
    assert [p["name"] for p in _only(body)["params"]] == ["x", "node"]


def test_yaml_with_number_keys():
    doc = {"openapi": "3.1.0", "paths": {"/a": {"get": {"responses": {200: {"content": {"text/csv": {}}}}}, "x": 1}}}
    assert parse_schema(yaml.safe_dump(doc).encode(), URL) == Schema("https://api.example.internal", [])


# req: connect, rest, schema, refused
@pytest.mark.parametrize(
    "body, error",
    [
        (b"  <!DOCTYPE html><html></html>", "this is a web page, not an OpenAPI schema"),
        (b"<!-- HTML for static distribution bundle build -->\n<html>", "this is a web page"),
        (b'<?xml version="1.0"?><html>', "this is a web page"),
        (b'{"a": 1}', "this is not an OpenAPI schema"),
        (b"just text", "this is not an OpenAPI schema"),
        (b"a: [", "this is not an OpenAPI schema"),
        (b'{"openapi": "3.0.0", "paths": []}', "this is not an OpenAPI schema"),
        (b"", "this is not an OpenAPI schema"),
    ],
)
def test_something_else_is_refused(body, error):
    with pytest.raises(ApiError, match=error):
        parse_schema(body, URL)
