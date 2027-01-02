"""REST driver (`httpx`, one GET per page). Each GET endpoint is a table, and a
query is a request line, `GET /path?name=value`; paging rides on parameters
whose whole value is `$limit`, `$offset` or `$page`, and the rows are found in
the answer (docs/specs/rest.md)."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import asdict, dataclass
from time import monotonic
from typing import Any, NamedTuple
from urllib.parse import unquote

import httpx

from .base import (
    DEFAULT_LIST_LIMIT,
    RUN_SQL_TIMEOUT_SECONDS,
    SCRIPT_ROW_CAP,
    DatabasesResult,
    Err,
    FieldsResult,
    QueryRows,
    RowsResult,
    StatementResult,
    TablesResult,
    TextResult,
    parse_read_only,
    query_timeout,
    run_script,
)
from .http_api import ApiError, Reply, csv_of, message, request, rows_of, sort_rows, table_of
from .openapi import PARAMETER, Schema, parse_schema, path_parameter

SCHEMA_KEPT_SECONDS = 600


@dataclass(frozen=True)
class RestConfig:
    schema_url: str = ""
    base_url: str = ""
    endpoints: str = ""  # one path a line
    header: str = "Authorization"
    # The header's value, or the OAuth client secret when `token_url` is set.
    password: str = ""
    token_url: str = ""
    client_id: str = ""
    scope: str = ""
    audience: str = ""
    read_only: bool = False


def parse_rest_config(body: Any) -> tuple[RestConfig | None, str | None]:
    b = body if isinstance(body, dict) else {}

    def text(key: str) -> str:
        v = b.get(key)
        return v.strip() if isinstance(v, str) else ""

    schema_url, base_url, token_url = text("schema_url"), text("base_url"), text("token_url")
    if not schema_url and not base_url:
        return None, "schema URL or base URL required"
    for label, url in (("schema", schema_url), ("base", base_url), ("token", token_url)):
        if url and not url.startswith(("http://", "https://")):
            return None, f"valid {label} URL required"
    if "?" in base_url or "#" in base_url:  # paths are appended to it
        return None, "valid base URL required"
    endpoints = "" if schema_url else text("endpoints")
    if not schema_url:
        try:
            typed_tables(endpoints)
        except ApiError as e:
            return None, str(e)
    raw_password = b.get("password")
    password = raw_password if isinstance(raw_password, str) else ""
    read_only, err = parse_read_only(body)
    if err:
        return None, err
    return RestConfig(
        schema_url,
        base_url,
        endpoints,
        text("header") or "Authorization",
        password,
        token_url,
        text("client_id"),
        text("scope"),
        text("audience"),
        read_only,
    ), None


class Request(NamedTuple):
    path: str
    query: list[tuple[str, str]]  # name and value, percent-encoded as written

    def target(self) -> str:
        return self.path + ("?" + "&".join(f"{k}={v}" for k, v in self.query) if self.query else "")


PAGING = ("$limit", "$offset", "$page")


def _target(text: str) -> Request:
    """`/path?name=value` taken apart. Raises when it could leave the base URL."""
    path, _, query = text.replace("#", "%23").partition("?")
    if not path.startswith("/") or path.startswith("//"):
        raise ApiError("start the path with one /, as in GET /items")
    if ".." in re.split(r"[/\\]", unquote(path)):
        raise ApiError("'..' is not allowed in a path")
    pairs = (pair.partition("=") for pair in query.split("&") if pair)
    return Request(path, [(name, value) for name, _, value in pairs])


def parse_request(text: str) -> Request:
    """The one request of `text`; `#` lines and blank ones are skipped."""
    lines = [s.strip() for s in text.splitlines() if s.strip() and not s.strip().startswith("#")]
    if len(lines) != 1:
        raise ApiError("one request at a time, as in GET /items")
    method, _, target = lines[0].partition(" ")
    if method.upper() != "GET":
        raise ApiError("refused: only GET runs here")
    parsed = _target(target.strip())
    if unfilled := PARAMETER.search(target):
        raise ApiError(f"fill in {unfilled.group()}")
    return parsed


def fill_paging(r: Request, limit: int, offset: int) -> tuple[Request, str]:
    """`r` with its paging variables filled, and who pages: the API by `page` or
    `offset`, or `client` when the request cannot say where to start; then a
    size asks for everything up to the page's last row."""
    used = {value for _, value in r.query}
    mode = "page" if "$page" in used else "offset" if "$offset" in used else "client"
    values = {
        "$limit": str(offset + limit if mode == "client" else limit),
        "$offset": str(offset),
        "$page": str(offset // max(limit, 1) + 1),
    }
    return r._replace(query=[(k, values.get(v, v)) for k, v in r.query]), mode


# The words of a key that counts an answer's rows (`totalResults`, `numFound`),
# and not something of an item's own (`commentCount`, `pageCount`).
_COUNTS = {"count", "total", "found", "hits"}
_COUNTED = _COUNTS | {
    "num",
    "number",
    "nb",
    "of",
    "result",
    "results",
    "item",
    "items",
    "records",
    "rows",
    "elements",
    "odata",
}
_PAGING = ({"offset"}, {"page"}, {"next"}, {"next", "page"}, {"has", "more"}, {"has", "next"})


def _words(key: str) -> set[str]:
    return {w.lower() for w in re.findall(r"[a-z]+|[A-Z][a-z]*", key)}


def _counts_none(d: dict[str, Any]) -> bool:
    """Whether `d` says it found nothing: an empty list beside a row count of 0."""
    if not any(v == [] for v in d.values()):
        return False
    counts = (
        v.get("value") if isinstance(v, dict) else v
        for k, v in d.items()
        if _COUNTS & _words(k) and _words(k) <= _COUNTED
    )
    return any(n == 0 and not isinstance(n, bool) for n in counts)


def _is_empty_page(d: dict[str, Any]) -> bool:
    """Whether `d`, or an object in it, is a page without rows."""
    if any(v == [] for v in d.values()) and (
        d.get("type") == "FeatureCollection" or any(_words(k) in _PAGING for k in d)
    ):
        return True
    return any(_is_empty_page(v) for v in d.values() if isinstance(v, dict))


def _found_none(answer: dict[str, Any]) -> bool:
    """Whether the answer counts no rows at or above its outermost list of
    objects, which is then of something else, such as facets."""
    level = [answer]
    while level:
        if any(_counts_none(d) for d in level):
            return True
        values = [v for d in level for v in d.values()]
        if any(isinstance(v, list) and v and all(isinstance(x, dict) for x in v) for v in values):
            return False
        level = [v for v in values if isinstance(v, dict)]
    return False


def _without_items(d: dict[str, Any]) -> dict[str, Any]:
    """`d` less the objects in it that have an `id`: their lists are their own."""
    nested = {k: v for k, v in d.items() if not (isinstance(v, dict) and "id" in v)}
    return {k: _without_items(v) if isinstance(v, dict) else v for k, v in nested.items()}


def rows_from(answer: Any) -> QueryRows:
    """The answer's rows (docs/specs/rest.md, "Rows")."""
    if answer == []:
        return QueryRows([], [])
    if isinstance(answer, list) and all(isinstance(item, dict) for item in answer):
        return table_of(answer)
    if not isinstance(answer, dict):
        return table_of([{"value": answer}])
    if "id" in answer:
        return table_of([answer])
    searched = _without_items(answer)
    if _found_none(searched):
        return QueryRows([], [])
    items, _ = rows_of(searched)
    if items is None and _is_empty_page(searched):
        items = []
    return table_of([answer] if items is None else items)


def typed_tables(endpoints: str) -> list[dict[str, Any]]:
    """The endpoints typed one a line, as tables. Raises on a line that is not a path."""
    tables: dict[str, dict[str, Any]] = {}
    for line in filter(None, (s.strip() for s in endpoints.splitlines())):
        try:
            r = _target(line)
        except ApiError as e:
            raise ApiError(f"endpoint '{line}': {str(e).partition(',')[0]}") from None
        used = {value for _, value in r.query}
        name = r._replace(query=[(k, v) for k, v in r.query if v not in PAGING]).target()
        if name in tables:
            raise ApiError(f"endpoint '{name}' is listed twice")
        tables[name] = {
            "name": name,
            "rows": None,
            "bytes": None,
            "query": f"GET {r.target()}",
            "params": [path_parameter(p) for p in dict.fromkeys(PARAMETER.findall(line))],
            "paging": "page" if "$page" in used else "offset" if "$offset" in used else None,
            "max_limit": None,
        }
    if not tables:
        raise ApiError("list at least one endpoint")
    return [tables[name] for name in sorted(tables)]


def _check_status(reply: Reply) -> None:
    """Raises with what the API said unless the answer is a good one."""
    if 300 <= reply.status < 400:
        raise ApiError(f"HTTP {reply.status}: the API moved this to {reply.headers.get('location', 'nowhere')}")
    if not 200 <= reply.status < 300:
        wait = reply.headers.get("retry-after", "")
        again = f" Try again {f'in {wait} seconds' if wait.isdigit() else f'after {wait}'}." if wait else ""
        raise ApiError(f"HTTP {reply.status}: {reply.body[:800].decode('utf-8', 'replace')[:200]}{again}")


def _answer(reply: Reply) -> Any:
    """The JSON of a good answer."""
    _check_status(reply)
    try:
        return json.loads(reply.body)
    except ValueError:
        raise ApiError("the answer is not JSON") from None


def same_origin(a: str, b: str) -> bool:
    """Whether both URLs are one scheme, host and port: where one's secret may go, so may the other's."""
    at = [(u.scheme, u.host, u.port or {"http": 80, "https": 443}.get(u.scheme)) for u in (httpx.URL(a), httpx.URL(b))]
    return at[0] == at[1]


# Schemas read, in process memory: the connection's settings -> (schema, the
# monotonic time it is read again).
KEPT: dict[RestConfig, tuple[Schema, float]] = {}


async def api_of(config: RestConfig, timeout: float, fresh: bool = False) -> Schema:
    """The API's address and endpoints. Raises rather than let a schema choose
    where the connection's secret goes."""
    if not config.schema_url:
        return Schema(config.base_url, typed_tables(config.endpoints))
    held = KEPT.get(config)
    if held and not fresh and held[1] > monotonic():
        return held[0]
    signs_in = bool(config.password or config.token_url)
    auth = config if config.base_url and same_origin(config.base_url, config.schema_url) else None
    reply = await request(auth, "GET", config.schema_url, timeout, "the schema is too large to read")
    if reply.status in (401, 403) and signs_in and not config.base_url:
        raise ApiError(
            f"HTTP {reply.status} reading the schema. "
            "If the schema needs your secret, enter the API's address as Base URL."
        )
    _check_status(reply)
    schema = await asyncio.to_thread(parse_schema, reply.body, config.schema_url)
    if config.base_url:
        schema = schema._replace(base_url=config.base_url)
    elif signs_in and not same_origin(schema.base_url, config.schema_url):
        raise ApiError(f"The schema points to {schema.base_url}. Enter it as Base URL to send your secret there.")
    if not schema.base_url.startswith(("http://", "https://")):
        raise ApiError("the schema names no web address for the API: enter it as Base URL")
    if not schema.tables:
        raise ApiError("the schema lists no GET endpoint that can be read")
    KEPT[config] = (schema, monotonic() + SCHEMA_KEPT_SECONDS)
    return schema


class RestDriver:
    type: str = "rest"
    requires_database: bool = False
    ident_quote: str = '"'
    backslash_escapes: bool = False
    doubles_quotes: bool = True
    string_quote: str = "'"

    def parse_config(self, body: Any) -> tuple[RestConfig | None, str | None]:
        return parse_rest_config(body)

    def config_to_dict(self, config: RestConfig) -> dict[str, Any]:
        return asdict(config)

    def config_from_dict(self, data: dict[str, Any]) -> RestConfig:
        return RestConfig(**data)

    async def _get(self, config: RestConfig, target: str, timeout: float) -> Reply:
        url = (await api_of(config, timeout)).base_url.rstrip("/") + target
        return await request(config, "GET", url, timeout, "add the API's limit parameter")

    async def _check(self, config: RestConfig) -> str:
        """What answered: the schema, read afresh, or else an endpoint. Raises when none does."""
        timeout = query_timeout.get()
        if config.schema_url:
            n = len((await api_of(config, timeout, fresh=True)).tables)
            return f"{n} endpoint{'' if n == 1 else 's'}"
        for table in typed_tables(config.endpoints):
            if not table["params"]:
                r, _ = fill_paging(parse_request(table["query"]), 1, 0)
                _answer(await self._get(config, r.target(), timeout))
                return f"{table['name']} answered"
        await self._get(config, "", timeout)
        return f"{config.base_url} answered"

    async def test(self, config: RestConfig) -> dict[str, Any]:
        try:
            return {"ok": True, "message": f"Connected — {await self._check(config)}"}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "message": message(e)}

    async def list_databases(
        self, config: RestConfig, limit: int = DEFAULT_LIST_LIMIT, current: str | None = None
    ) -> DatabasesResult | Err:
        # No picker. Connecting checks through this, so ask the API something.
        try:
            await self._check(config)
        except Exception as e:  # noqa: BLE001
            return Err(message(e))
        return DatabasesResult([])

    async def list_tables(
        self, config: RestConfig, database: str | None, union: bool = False, limit: int = DEFAULT_LIST_LIMIT
    ) -> TablesResult | Err:
        try:
            return TablesResult((await api_of(config, query_timeout.get())).tables)
        except Exception as e:  # noqa: BLE001
            return Err(message(e))

    async def _page(
        self,
        config: RestConfig,
        text: str,
        limit: int,
        offset: int,
        order_by: list[dict[str, Any]] | None,
        timeout: float,
    ) -> RowsResult:
        """One page: paged by the API when the request says where to start, else
        cut from the answer. Sorting is of the rows that arrived."""
        sort_rows(QueryRows([], []), order_by)  # a bad sort column is refused before the request
        asked = parse_request(text)
        filled, mode = fill_paging(asked, limit, offset)
        rows = rows_from(_answer(await self._get(config, filled.target(), timeout)))
        if mode != "client":
            return RowsResult(sort_rows(rows, order_by))
        # With a size sent, only the page's own rows are all here: cut, then sort.
        if filled == asked:
            rows = sort_rows(rows, order_by)
        rows = QueryRows(rows.meta, rows.data[offset : offset + limit])
        return RowsResult(rows if filled == asked else sort_rows(rows, order_by))

    async def run_query(
        self,
        config: RestConfig,
        sql: str,
        database: str | None,
        limit: int,
        offset: int,
        order_by: list[dict[str, Any]] | None,
    ) -> RowsResult | Err:
        try:
            return await self._page(config, sql, limit, offset, order_by, query_timeout.get())
        except Exception as e:  # noqa: BLE001
            return Err(message(e))

    async def run_sql(self, config: RestConfig, sql: str, database: str | None, max_rows: int) -> RowsResult | Err:
        try:
            return await self._page(config, sql, max_rows, 0, None, RUN_SQL_TIMEOUT_SECONDS)
        except Exception as e:  # noqa: BLE001
            return Err(message(e))

    async def export_csv(
        self,
        config: RestConfig,
        sql: str,
        database: str | None,
        limit: int,
        offset: int,
        order_by: list[dict[str, Any]] | None,
    ) -> TextResult | Err:
        r = await self.run_query(config, sql, database, limit, offset, order_by)
        return r if isinstance(r, Err) else TextResult(csv_of(r.rows))

    async def describe_query(self, config: RestConfig, sql: str, database: str | None) -> FieldsResult | Err:
        r = await self.run_query(config, sql, database, 1, 0, None)
        if isinstance(r, Err):
            return r
        return FieldsResult([{"name": c.name, "type": c.type} for c in r.rows.meta])

    async def _more(self, config: RestConfig, stmt: str, got: int) -> bool:
        """Whether rows follow a first page shorter than asked for: an API may
        cap its pages without saying so. One that pages by neither `$page` nor
        `$offset` cannot be asked; an error is how some answer past the end."""
        _, mode = fill_paging(parse_request(stmt), SCRIPT_ROW_CAP, 0)
        if mode == "client":
            return False
        start = got if mode == "offset" else SCRIPT_ROW_CAP
        r = await self.run_query(config, stmt, None, SCRIPT_ROW_CAP, start, None)
        return not isinstance(r, Err) and bool(r.rows.data)

    async def execute_script(self, config: RestConfig, sql: str, database: str | None) -> list[StatementResult]:
        # Every request reads, so a read-only connection's path serves them all.
        async def run_one(stmt: str) -> StatementResult:
            # A filled $limit stays at 100: many APIs refuse a larger page.
            sized = re.search(r"=\$limit(?=&|\s|$)", stmt) is not None
            r = await self.run_sql(config, stmt, database, SCRIPT_ROW_CAP + (not sized))
            if isinstance(r, Err):
                return StatementResult(stmt, False, message=r.message)
            got = len(r.rows.data)
            more = sized and got >= SCRIPT_ROW_CAP
            if 0 < got < SCRIPT_ROW_CAP:
                more = await self._more(config, stmt, got)
            return StatementResult(stmt, True, rows=r.rows, truncated=more)

        return await run_script(sql, run_one, dialect="rest")
