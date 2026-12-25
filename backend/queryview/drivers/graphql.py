"""GraphQL driver (`httpx`, one POST per page). No database picker; the
Explorer lists the root query fields. A response's first list of objects is
the rows, nested values stay JSON, and paging rides on variables the query
declares (docs/architecture/graphql.md)."""

from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass
from typing import Any

import httpx

from .base import (
    DEFAULT_LIST_LIMIT,
    RUN_SQL_TIMEOUT_SECONDS,
    SCRIPT_ROW_CAP,
    SCRIPT_TIMEOUT_SECONDS,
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
    mask_sql,
    page_cursor,
    parse_read_only,
    query_timeout,
    run_read_only_script,
    run_script,
    shared_client,
    to_csv,
    to_json_value,
)

MAX_RESPONSE_BYTES = 20 * 1024 * 1024


@dataclass(frozen=True)
class GraphqlConfig:
    url: str
    header: str = "Authorization"
    # The header's value, or the OAuth client secret when `token_url` is set.
    # Named `password` so the connection store blanks and keeps it like any other.
    password: str = ""
    token_url: str = ""
    client_id: str = ""
    scope: str = ""
    audience: str = ""
    read_only: bool = False  # scripts run read-only too (docs/user_guide/connect.md)


def parse_graphql_config(body: Any) -> tuple[GraphqlConfig | None, str | None]:
    b = body if isinstance(body, dict) else {}

    def text(key: str) -> str:
        v = b.get(key)
        return v.strip() if isinstance(v, str) else ""

    url, token_url = text("url"), text("token_url")
    if not url.startswith(("http://", "https://")):
        return None, "valid URL required"
    if token_url and not token_url.startswith(("http://", "https://")):
        return None, "valid token URL required"
    raw_password = b.get("password")
    password = raw_password if isinstance(raw_password, str) else ""
    read_only, err = parse_read_only(body)
    if err:
        return None, err
    return GraphqlConfig(
        url,
        text("header") or "Authorization",
        password,
        token_url,
        text("client_id"),
        text("scope"),
        text("audience"),
        read_only,
    ), None


class GraphqlError(Exception):
    """A failure whose message is already what the user should read."""


def _message(e: BaseException) -> str:
    return str(e) if isinstance(e, GraphqlError) else error_message(e)


# OAuth access tokens, in process memory only: (token URL, client ID, scope,
# audience) -> (token, the monotonic time it stops being reused).
TOKENS: dict[tuple[str, ...], tuple[str, float]] = {}


async def access_token(config: GraphqlConfig, timeout: float, fresh: bool = False) -> str:
    """The client-credentials access token for `config`, from memory unless
    `fresh` or within 30 seconds of expiring."""
    key = (config.token_url, config.client_id, config.password, config.scope, config.audience)
    held = TOKENS.get(key)
    if held and not fresh and held[1] > time.monotonic():
        return held[0]
    form = {"grant_type": "client_credentials", "client_id": config.client_id, "client_secret": config.password}
    form |= {k: v for k, v in (("scope", config.scope), ("audience", config.audience)) if v}
    try:
        r = await shared_client().post(config.token_url, data=form, timeout=timeout)
    except httpx.RemoteProtocolError:  # a kept-alive connection the server closed: ask once more
        r = await shared_client().post(config.token_url, data=form, timeout=timeout)
    try:
        answer = r.json()
        token = answer["access_token"]
    except (ValueError, KeyError, TypeError):
        token = None
    if r.status_code != 200 or not isinstance(token, str):
        raise GraphqlError(f"token request failed: HTTP {r.status_code}")
    lifetime = answer.get("expires_in")
    TOKENS[key] = (token, time.monotonic() + (lifetime if isinstance(lifetime, (int, float)) else 3600) - 30)
    return token


async def _send(config: GraphqlConfig, payload: dict[str, Any], timeout: float, fresh: bool) -> tuple[int, bytes]:
    """One POST: its status and body, read as it arrives and abandoned past MAX_RESPONSE_BYTES."""
    if config.token_url:
        headers = {"Authorization": f"Bearer {await access_token(config, timeout, fresh)}"}
    else:
        headers = {config.header: config.password} if config.password else {}
    body = bytearray()
    async with shared_client().stream("POST", config.url, json=payload, headers=headers, timeout=timeout) as r:
        async for chunk in r.aiter_bytes():
            body += chunk
            if len(body) > MAX_RESPONSE_BYTES:
                raise GraphqlError(
                    f"response over {MAX_RESPONSE_BYTES // 2**20} MB: add the API's limit argument, "
                    "or declare $limit and $offset"
                )
        return r.status_code, bytes(body)


async def post(config: GraphqlConfig, query: str, variables: dict[str, Any], timeout: float) -> dict[str, Any]:
    """The response's `data`. Raises when the request or the sign-in fails,
    the body is too large, it carries `errors`, or it is not a GraphQL answer.
    An OAuth connection answered 401 signs in afresh and asks once more."""
    payload = {"query": query, "variables": variables}
    try:
        status, body = await _send(config, payload, timeout, fresh=False)
    except httpx.RemoteProtocolError:
        # A kept-alive connection the server closed as we wrote to it. A read
        # is safe to send again; a mutation may have run, so it is not.
        if operation_refusal(query):
            raise
        status, body = await _send(config, payload, timeout, fresh=False)
    if status == 401 and config.token_url:
        status, body = await _send(config, payload, timeout, fresh=True)
    try:
        payload = json.loads(body)
    except ValueError:
        payload = None
    if isinstance(payload, dict) and payload.get("errors"):
        errors = payload["errors"] if isinstance(payload["errors"], list) else [payload["errors"]]
        raise GraphqlError(
            "GraphQLError: " + "; ".join(str(e.get("message", e)) if isinstance(e, dict) else str(e) for e in errors)
        )
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
        raise GraphqlError(f"HTTP {status}: {body[:800].decode('utf-8', 'replace')[:200]}")
    return payload["data"]


_REFUSED = Err("refused: only a query runs here, not a mutation or subscription")


def operation_refusal(text: str) -> Err | None:
    """The refusal for a document holding a mutation or subscription operation:
    the word opening a definition, not one used as a name."""
    depth, opens = 0, True
    for m in re.finditer(r"[{}()]|[A-Za-z_]\w*", mask_sql(text, "graphql")):
        token = m.group()
        if token in "{(":
            depth += 1
        elif token in "})":
            depth -= 1
            opens = token == "}" and depth == 0
        elif depth == 0:
            if opens and token in ("mutation", "subscription"):
                return _REFUSED
            opens = False
    return None


def declared_variables(text: str) -> set[str]:
    """The variable names the document's operations declare: `$name:` (a use,
    `limit: $limit`, has no colon after it)."""
    return {m.group(1) for m in re.finditer(r"\$(\w+)\s*:", mask_sql(text, "graphql"))}


def page_variables(declared: set[str], limit: int, offset: int, cursor: str | None) -> tuple[dict[str, Any], str]:
    """The paging variables to send, and who pages: `cursor` or `server` (the
    API), or `client` when the query cannot be told where to start; then a
    size variable asks for everything up to the page's last row."""
    mode = "cursor" if "after" in declared else "server" if declared & {"offset", "page"} else "client"
    size = offset + limit if mode == "client" else limit
    values = {
        "limit": size,
        "perPage": size,
        "first": size,
        "offset": offset,
        "page": offset // max(limit, 1) + 1,
        "after": cursor,
    }
    return {k: v for k, v in values.items() if k in declared}, mode


def rows_of(data: Any) -> tuple[list[Any] | None, dict[str, Any] | None]:
    """The first list of objects in `data`, breadth-first through single
    objects, and the `pageInfo` beside it. Relay `edges` become their nodes.
    With none, an empty list counts as no rows unless a value sits beside it."""
    queue = [data] if isinstance(data, dict) else []
    empty: tuple[list[Any], dict[str, Any] | None] | None = None
    while queue:
        d = queue.pop(0)
        info = d.get("pageInfo") if isinstance(d.get("pageInfo"), dict) else None
        for k, v in d.items():
            if not isinstance(v, list):
                continue
            if v and all(isinstance(x, dict) for x in v):
                if k == "edges" and all(isinstance(x.get("node"), dict) for x in v):
                    v = [x["node"] for x in v]
                return v, info
            if not v and (k in ("edges", "nodes") or info):
                return v, info  # a page with no rows, whatever lists sit beside it
            if not v and empty is None and all(x is None or isinstance(x, (list, dict)) for x in d.values()):
                empty = (v, info)
        queue += [v for v in d.values() if isinstance(v, dict)]
    return empty or (None, None)


_TYPE_NAMES = {bool: "Boolean", int: "Integer", float: "Float", str: "String", list: "List", dict: "Map"}


def to_rows(data: dict[str, Any]) -> QueryRows:
    """A row per item of the response's list of objects; with none, one row of
    the root fields. A column is typed after its first non-null value."""
    items, _ = rows_of(data)
    if items is None:
        items = [data]
    names = list(dict.fromkeys(k for item in items for k in item))
    types = []
    for name in names:
        first = next((item[name] for item in items if item.get(name) is not None), None)
        types.append(_TYPE_NAMES.get(type(first), ""))
    rows = [[to_json_value(item.get(n)) for n in names] for item in items]
    return QueryRows([Column(n, t) for n, t in zip(names, types, strict=True)], rows)


def _sort_key(v: Any) -> tuple[int, float, str]:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return (0, v, "")
    return (1, 0, json.dumps(v, ensure_ascii=False, sort_keys=True))


def sort_rows(rows: QueryRows, order_by: list[dict[str, Any]] | None) -> QueryRows:
    """`rows` sorted by `[{"name","dir"}]`, nulls last in both directions."""
    order = build_order_by(order_by, '"', backslash_escapes=True)  # its refusal, and whether there is any
    if not order:
        return rows
    names = [c.name for c in rows.meta]
    data = rows.data
    for col in reversed([c for c in order_by or [] if isinstance(c, dict) and c.get("name") in names]):
        i = names.index(col["name"])
        desc = str(col.get("dir", "")).upper() == "DESC"
        filled = sorted((r for r in data if r[i] is not None), key=lambda r: _sort_key(r[i]), reverse=desc)
        data = filled + [r for r in data if r[i] is None]
    return QueryRows(rows.meta, data)


# Introspection, kept shallow for APIs that limit query depth: a field's type
# three wrappers deep (`[Item!]!`), an argument's two.
_TYPE = "kind name ofType { kind name ofType { kind name ofType { kind name } } }"
_ARG_TYPE = "kind name ofType { kind name ofType { kind name } }"
_FIELDS = f"fields {{ name args {{ name defaultValue type {{ {_ARG_TYPE} }} }} type {{ {_TYPE} }} }}"
_TYPES_PER_REQUEST = 50


def _named(type_ref: dict[str, Any]) -> dict[str, Any]:
    """The named type under a reference's NON_NULL and LIST wrappers."""
    while type_ref.get("ofType"):
        type_ref = type_ref["ofType"]
    return type_ref


def _sdl(type_ref: dict[str, Any]) -> str:
    """A type reference as written in a variable declaration: `Int!`, `[ID!]`."""
    inner = type_ref.get("ofType")
    if type_ref["kind"] == "NON_NULL" and inner:
        return _sdl(inner) + "!"
    if type_ref["kind"] == "LIST" and inner:
        return f"[{_sdl(inner)}]"
    return type_ref.get("name") or ""


def _paging_arguments(args: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """(argument, paging variable) pairs for a field's paging arguments, by name."""
    names = {a["name"] for a in args}

    def pick(*candidates: str) -> str | None:
        return next((c for c in candidates if c in names), None)

    if {"first", "after"} <= names:
        return [("first", "first"), ("after", "after")]
    if "page" in names and (size := pick("perPage", "pageSize", "limit")):
        return [("page", "page"), (size, "perPage")]
    if (size := pick("limit", "take")) and (start := pick("offset", "skip")):
        return [(size, "limit"), (start, "offset")]
    return []


def _needs_argument(field: dict[str, Any], filled: tuple[str, ...] = ()) -> bool:
    return any(
        a["type"]["kind"] == "NON_NULL" and a["defaultValue"] is None and a["name"] not in filled for a in field["args"]
    )


def _selection(name: str | None, types: dict[str, dict[str, Any]], missing: set[str], descend: bool) -> str:
    """What to select of type `name`: its scalars; a connection's page info and
    nodes; with `descend`, a scalar-less type's object fields, one level down.
    A type not yet in `types` is added to `missing` and selects nothing."""
    if not name:
        return ""
    if name not in types:
        missing.add(name)
        return ""
    fields = {f["name"]: f for f in types[name].get("fields") or [] if not _needs_argument(f)}

    def of(field: str, deeper: bool = False) -> str:
        return _selection(_named(fields[field]["type"]).get("name"), types, missing, deeper)

    if "pageInfo" in fields and "nodes" in fields:
        return f"pageInfo {{ endCursor hasNextPage }} nodes {{ {of('nodes')} }}" if of("nodes") else ""
    if "pageInfo" in fields and "edges" in fields:
        edge = types.get(_named(fields["edges"]["type"]).get("name") or "")
        node = next((f for f in (edge or {}).get("fields") or [] if f["name"] == "node"), None)
        if edge is None:
            return of("edges")  # only to report the edge type missing
        inner = _selection(_named(node["type"]).get("name"), types, missing, False) if node else ""
        return f"pageInfo {{ endCursor hasNextPage }} edges {{ node {{ {inner} }} }}" if inner else ""
    scalars = [n for n, f in fields.items() if _named(f["type"])["kind"] in ("SCALAR", "ENUM")]
    if scalars or not descend:
        return " ".join(scalars)
    return " ".join(f"{n} {{ {of(n)} }}" for n in fields if of(n))


def browse_query(field: dict[str, Any], types: dict[str, dict[str, Any]], missing: set[str]) -> str | None:
    """The query that browses root field `field`, or None when it has nothing
    to select or needs an argument that is not a paging one."""
    paging = _paging_arguments(field["args"])
    if _needs_argument(field, tuple(arg for arg, _ in paging)):
        return None
    selection = _selection(_named(field["type"]).get("name"), types, missing, True)
    if not selection:
        return None
    if not paging:
        return f"{{ {field['name']} {{ {selection} }} }}"
    arg_types = {a["name"]: _sdl(a["type"]) for a in field["args"]}
    declared = ", ".join(f"${var}: {arg_types[arg]}" for arg, var in paging)
    passed = ", ".join(f"{arg}: ${var}" for arg, var in paging)
    return f"query ({declared}) {{ {field['name']}({passed}) {{ {selection} }} }}"


async def _fetch_types(config: GraphqlConfig, names: list[str], timeout: float) -> dict[str, dict[str, Any]]:
    """The named types' fields, at most 50 to a request; a refused request is
    asked again as two halves (a complexity limit), down to one type."""
    if len(names) > _TYPES_PER_REQUEST:
        head = await _fetch_types(config, names[:_TYPES_PER_REQUEST], timeout)
        return head | await _fetch_types(config, names[_TYPES_PER_REQUEST:], timeout)
    aliases = " ".join(f"t{j}: __type(name: {json.dumps(n)}) {{ name {_FIELDS} }}" for j, n in enumerate(names))
    try:
        data = await post(config, f"{{ {aliases} }}", {}, timeout)
    except GraphqlError:
        if len(names) < 2:
            raise
        half = len(names) // 2
        return await _fetch_types(config, names[:half], timeout) | await _fetch_types(config, names[half:], timeout)
    # Some APIs answer any introspection with their one cached copy of the whole schema.
    whole = data.get("__schema")
    types = whole.get("types") or [] if isinstance(whole, dict) else data.values()
    return {t["name"]: t for t in types if isinstance(t, dict) and t.get("name")}


class GraphqlDriver:
    type: str = "graphql"
    requires_database: bool = False
    ident_quote: str = '"'
    backslash_escapes: bool = True
    doubles_quotes: bool = False
    string_quote: str = '"'

    def parse_config(self, body: Any) -> tuple[GraphqlConfig | None, str | None]:
        return parse_graphql_config(body)

    def config_to_dict(self, config: GraphqlConfig) -> dict[str, Any]:
        return asdict(config)

    def config_from_dict(self, data: dict[str, Any]) -> GraphqlConfig:
        return GraphqlConfig(**{k: v for k, v in data.items() if k in GraphqlConfig.__dataclass_fields__})

    async def test(self, config: GraphqlConfig) -> dict[str, Any]:
        try:
            data = await post(config, "{ __typename }", {}, query_timeout.get())
            return {"ok": True, "message": f"Connected — __typename returned {data.get('__typename')}"}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "message": _message(e)}

    async def list_databases(
        self, config: GraphqlConfig, limit: int = DEFAULT_LIST_LIMIT, current: str | None = None
    ) -> DatabasesResult | Err:
        # No picker: an endpoint is one schema. Connecting checks through this, so ask the API something.
        try:
            await post(config, "{ __typename }", {}, query_timeout.get())
        except Exception as e:  # noqa: BLE001
            return Err(_message(e))
        return DatabasesResult([])

    async def list_tables(
        self, config: GraphqlConfig, database: str | None, union: bool = False, limit: int = DEFAULT_LIST_LIMIT
    ) -> TablesResult | Err:
        # The "tables" are the root query fields. Types are fetched as the
        # browse queries turn out to need them: the fields' own, then at most
        # twice more (a wrapper's lists, a connection's edges and nodes).
        timeout = query_timeout.get()
        try:
            schema = await post(config, "{ __schema { queryType { name } } }", {}, timeout)
            root = schema["__schema"]["queryType"]["name"]
            types = await _fetch_types(config, [root], timeout)
            fields = sorted(types[root].get("fields") or [], key=lambda f: f["name"])
            for fetches_left in (3, 2, 1, 0):
                missing: set[str] = set()
                queries = [(f["name"], browse_query(f, types, missing)) for f in fields]
                fetched = await _fetch_types(config, sorted(missing), timeout) if missing and fetches_left else {}
                if not fetched:  # nothing more to learn: an unknown name comes back as no type
                    break
                types |= fetched
        except GraphqlError as e:
            if str(e).startswith("GraphQLError:"):
                return Err(f"the API refused introspection ({e}): write the query on the Dashboard page")
            return Err(str(e))
        except Exception as e:  # noqa: BLE001
            return Err(_message(e))
        return TablesResult([{"name": n, "rows": None, "bytes": None, "query": q} for n, q in queries if q])

    async def _page(
        self,
        config: GraphqlConfig,
        text: str,
        limit: int,
        offset: int,
        order_by: list[dict[str, Any]] | None,
        timeout: float,
    ) -> RowsResult:
        """One page: paged by the API when the query declares where to start,
        else cut from the response. Sorting is of the rows that arrived."""
        sort_rows(QueryRows([], []), order_by)  # a bad sort column is refused before the request
        cursor = page_cursor.get()
        variables, mode = page_variables(declared_variables(text), limit, offset, cursor)
        if mode == "cursor" and offset and cursor is None:
            raise GraphqlError(
                "a query paged by cursor ($after) has no page at an offset: only its first page shows here"
            )
        data = await post(config, text, variables, timeout)
        rows = to_rows(data)
        # With a size sent, only the page's own rows are all here: cut, then sort.
        cut = slice(offset, offset + limit) if mode == "client" else slice(None)
        if variables:
            rows = QueryRows(rows.meta, rows.data[cut])
        rows = sort_rows(rows, order_by)
        if not variables:
            rows = QueryRows(rows.meta, rows.data[cut])
        if mode != "cursor":
            return RowsResult(rows)
        items, info = rows_of(data)
        end = info.get("endCursor") if info and info.get("hasNextPage") and items else None
        return RowsResult(rows, cursor_paged=True, next_cursor=None if end is None else str(end))

    async def run_query(
        self,
        config: GraphqlConfig,
        sql: str,
        database: str | None,
        limit: int,
        offset: int,
        order_by: list[dict[str, Any]] | None,
    ) -> RowsResult | Err:
        try:
            return operation_refusal(sql) or await self._page(config, sql, limit, offset, order_by, query_timeout.get())
        except Exception as e:  # noqa: BLE001
            return Err(_message(e))

    async def run_sql(self, config: GraphqlConfig, sql: str, database: str | None, max_rows: int) -> RowsResult | Err:
        try:
            return operation_refusal(sql) or await self._page(config, sql, max_rows, 0, None, RUN_SQL_TIMEOUT_SECONDS)
        except Exception as e:  # noqa: BLE001
            return Err(_message(e))

    async def export_csv(
        self,
        config: GraphqlConfig,
        sql: str,
        database: str | None,
        limit: int,
        offset: int,
        order_by: list[dict[str, Any]] | None,
    ) -> TextResult | Err:
        r = await self.run_query(config, sql, database, limit, offset, order_by)
        if isinstance(r, Err):
            return r
        cells = [
            [json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v for v in row]
            for row in r.rows.data
        ]
        return TextResult(to_csv([c.name for c in r.rows.meta], cells))

    async def describe_query(self, config: GraphqlConfig, sql: str, database: str | None) -> FieldsResult | Err:
        # GraphQL names a selection's fields but the rows are found in the answer: ask for one.
        r = await self.run_query(config, sql, database, 1, 0, None)
        if isinstance(r, Err):
            return r
        return FieldsResult([{"name": c.name, "type": c.type} for c in r.rows.meta])

    async def execute_script(self, config: GraphqlConfig, sql: str, database: str | None) -> list[StatementResult]:
        # One document, sent as written: mutations run here and nowhere else.
        if config.read_only:
            return await run_read_only_script(self, config, sql, database, "graphql")

        async def run_one(stmt: str) -> StatementResult:
            try:
                rows = to_rows(await post(config, stmt, {}, SCRIPT_TIMEOUT_SECONDS))
            except Exception as e:  # noqa: BLE001
                return StatementResult(stmt, False, message=_message(e))
            return StatementResult(stmt, True, rows=QueryRows(rows.meta, rows.data[: SCRIPT_ROW_CAP + 1]))

        return await run_script(sql, run_one, dialect="graphql")
