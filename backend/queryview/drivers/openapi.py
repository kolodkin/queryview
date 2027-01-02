"""An OpenAPI 3.x or Swagger 2.0 document as the REST driver's tables: its GET
endpoints with their parameters, and the API's base URL. No network, and only
references inside the document are followed (docs/specs/rest.md, "Schema")."""

from __future__ import annotations

import json
import re
from typing import Any, NamedTuple
from urllib.parse import urljoin, urlsplit

import yaml

from .http_api import ApiError

PARAMETER = re.compile(r"\{([A-Za-z_][\w.-]*)\}")
_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
_SIZE = ("limit", "perpage", "pagesize", "size", "rows")
_START = ("offset", "skip", "start")
_CURSOR = ("cursor", "after", "startingafter")


class Schema(NamedTuple):
    base_url: str
    tables: list[dict[str, Any]]


def path_parameter(name: str) -> dict[str, Any]:
    """A `{name}` to fill in, of which nothing else is known."""
    return {"name": name, "in": "path", "type": "string", "required": True, "options": None, "many": None}


def _dict(v: Any) -> dict[str, Any]:
    return v if isinstance(v, dict) else {}


def _list(v: Any) -> list[Any]:
    return v if isinstance(v, list) else []


def _load(body: bytes) -> dict[str, Any]:
    text = body.decode("utf-8-sig", "replace").lstrip()
    if text.startswith("<"):
        raise ApiError("this is a web page, not an OpenAPI schema: look for a link to its openapi.json or openapi.yaml")
    try:
        doc = json.loads(text)
    except ValueError:
        try:
            doc = yaml.load(text, Loader=_LOADER)
        except (yaml.YAMLError, ValueError):
            doc = None
    doc = _dict(doc)
    if not ("openapi" in doc or "swagger" in doc) or not isinstance(doc.get("paths"), dict):
        raise ApiError("this is not an OpenAPI schema")
    return doc


def _resolve(doc: dict[str, Any], node: Any) -> dict[str, Any]:
    """`node` with its `$ref` followed; empty when that leads nowhere, outside or round."""
    seen: set[str] = set()
    while isinstance(node, dict) and isinstance(ref := node.get("$ref"), str):
        if not ref.startswith("#/") or ref in seen:
            return {}
        seen.add(ref)
        node = doc
        for part in ref[2:].split("/"):
            node = _dict(node).get(part.replace("~1", "/").replace("~0", "~"))
    return _dict(node)


def _base_url(doc: dict[str, Any], schema_url: str) -> str:
    here = urlsplit(schema_url)
    origin = f"{here.scheme}://{here.netloc}"
    if "swagger" in doc:
        schemes = _list(doc.get("schemes")) or [here.scheme]
        scheme = "https" if "https" in schemes else schemes[0]
        host = f"{scheme}://{doc['host']}" if doc.get("host") else origin
        return (host + str(doc.get("basePath") or "")).rstrip("/")
    server = _dict(next(iter(_list(doc.get("servers"))), None))
    url = str(server.get("url") or "/")
    for name, variable in _dict(server.get("variables")).items():
        url = url.replace(f"{{{name}}}", str(_dict(variable).get("default", "")))
    return urljoin(schema_url, url).rstrip("/")


def _answers_json(doc: dict[str, Any], operation: dict[str, Any]) -> bool:
    """Whether the success answer is JSON, or is not described."""
    if "swagger" in doc:
        types = _list(operation.get("produces")) or _list(doc.get("produces"))
    else:
        # YAML reads a bare 200 as a number.
        responses = {str(k): v for k, v in _dict(operation.get("responses")).items()}
        answer = next((responses[k] for k in ("200", "2XX", "default") if k in responses), None)
        types = list(_dict(_resolve(doc, answer).get("content")))
    return not types or any("json" in str(t) or "*" in str(t) for t in types)


def _schema_of(doc: dict[str, Any], p: dict[str, Any]) -> dict[str, Any]:
    """What a parameter takes, the first real type of a choice; Swagger writes
    it in the parameter itself."""
    schema = _resolve(doc, p["schema"]) if "schema" in p else p
    choices = (_resolve(doc, c) for c in _list(schema.get("anyOf")) or _list(schema.get("oneOf")))
    return next((c for c in choices if c.get("type") not in (None, "null")), schema)


def _parameter(doc: dict[str, Any], p: dict[str, Any]) -> dict[str, Any]:
    schema = _schema_of(doc, p)
    many = None
    of = schema
    if _type(schema) == "array":
        of = _resolve(doc, schema.get("items"))
        repeated = p.get("collectionFormat") == "multi" if "swagger" in doc else p.get("explode", True)
        many = "repeat" if repeated else "comma"
    type_ = str(of.get("format") or _type(of))
    enum = [str(v) for v in _list(of.get("enum")) if v is not None]
    return {
        "name": str(p["name"]),
        "in": p["in"],
        "type": f"{type_} list" if many else type_,
        "required": p["in"] == "path" or p.get("required") is True,
        "options": enum or (["true", "false"] if type_ == "boolean" else None),
        "many": many,
    }


def _type(schema: dict[str, Any]) -> str:
    t = schema.get("type")
    return str(next((x for x in _list(t) if x != "null"), "string") if isinstance(t, list) else t or "string")


def _pages(schema: dict[str, Any]) -> bool:
    """Whether a parameter can carry a page: it takes a number, or does not say."""
    return "type" not in schema or _type(schema) in ("integer", "number")


def _takes_date(schema: dict[str, Any]) -> bool:
    return schema.get("format") in ("date", "date-time")


def _table(doc: dict[str, Any], path: str, item: dict[str, Any]) -> dict[str, Any] | None:
    """The endpoint as a table, or None when it cannot be read as one."""
    operation = _dict(item.get("get"))
    if not operation or not _answers_json(doc, operation):
        return None
    given: dict[tuple[str, str], dict[str, Any]] = {}
    for raw in _list(item.get("parameters")) + _list(operation.get("parameters")):
        p = _resolve(doc, raw)
        if isinstance(p.get("name"), str) and isinstance(p.get("in"), str):
            given[(p["in"], p["name"])] = p  # the operation's own replaces its path's
    if any(p.get("required") is True for (where, _), p in given.items() if where in ("header", "cookie")):
        return None

    queries = {name: p for (where, name), p in given.items() if where == "query"}
    plain = {re.sub(r"[_-]", "", name).lower(): name for name in queries}

    def number(*names: str) -> str | None:
        """The query's first parameter of these names that takes a number: a `start` can be a date."""
        found = (plain[n] for n in names if n in plain)
        return next((n for n in found if _pages(_schema_of(doc, queries[n]))), None)

    size = number(*_SIZE)
    page = number("page")
    start = None if page else number(*_START)
    # An `after` can be a date to filter by.
    cursors = {plain[n] for n in _CURSOR if n in plain and not _takes_date(_schema_of(doc, queries[plain[n]]))}
    filled = {page: "$page", start: "$offset", size: "$limit"}
    paging = "&".join(f"{name}={filled[name]}" for name in queries if name in filled)
    largest = _schema_of(doc, queries[size]).get("maximum") if size else None

    declared = {name: _parameter(doc, p) for (where, name), p in given.items() if where == "path"}
    params = [declared.get(name) or path_parameter(name) for name in dict.fromkeys(PARAMETER.findall(path))]
    hidden = {*filled, *cursors}
    params += [_parameter(doc, p) for name, p in queries.items() if name not in hidden]
    return {
        "name": path,
        "rows": None,
        "bytes": None,
        "query": f"GET {path}" + (f"?{paging}" if paging else ""),
        "params": params,
        "paging": "page" if page else "offset" if start else "cursor" if cursors else None,
        "max_limit": int(largest) if isinstance(largest, (int, float)) and largest >= 1 else None,
    }


def parse_schema(body: bytes, schema_url: str) -> Schema:
    """The document's base URL and GET endpoints, by path. Raises ApiError when
    it is not a schema."""
    doc = _load(body)
    found = (_table(doc, str(path), _resolve(doc, item)) for path, item in doc["paths"].items())
    return Schema(_base_url(doc, schema_url), sorted((t for t in found if t), key=lambda t: t["name"]))
