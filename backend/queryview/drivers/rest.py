"""REST driver (`httpx`, one GET per page). Each GET endpoint is a table, and a
query is a request line, `GET /path?name=value`; paging rides on parameters
whose whole value is `$limit`, `$offset` or `$page`, and the rows are found in
the answer (docs/specs/rest.md)."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from typing import Any, NamedTuple
from urllib.parse import unquote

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
_PARAMETER = re.compile(r"\{([A-Za-z_][\w.-]*)\}")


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
    lines = [s.strip() for s in text.splitlines() if s.strip() and not s.startswith("#")]
    if len(lines) != 1:
        raise ApiError("one request at a time, as in GET /items")
    method, _, target = lines[0].partition(" ")
    if method.upper() != "GET":
        raise ApiError("refused: only GET runs here")
    parsed = _target(target.strip())
    if unfilled := _PARAMETER.search(target):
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


_COUNTS = {"count", "total", "offset", "limit", "page", "next", "skip"}


def _counts(d: dict[str, Any]) -> bool:
    """Whether `d` describes a list rather than being an item: a key of it
    counts or pages (`totalResults`, `items-per-page`, `has_more`)."""
    for key in d:
        words = re.findall(r"[a-z]+|[A-Z][a-z]*", key)
        words = {w.lower() for w in words}
        if words & _COUNTS or {"has", "more"} <= words:
            return True
    return d.get("type") == "FeatureCollection"


def _without_items(d: dict[str, Any]) -> dict[str, Any]:
    """`d` less the objects in it that have an `id`: their lists are their own."""
    nested = {k: v for k, v in d.items() if not (isinstance(v, dict) and "id" in v)}
    return {k: _without_items(v) if isinstance(v, dict) else v for k, v in nested.items()}


def _is_empty_page(d: dict[str, Any]) -> bool:
    if any(v == [] for v in d.values()) and _counts(d):
        return True
    return any(_is_empty_page(v) for v in d.values() if isinstance(v, dict))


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
    items, _ = rows_of(searched)
    if items is None and _is_empty_page(searched):
        items = []
    return table_of([answer] if items is None else items)


def _path_parameter(name: str) -> dict[str, Any]:
    return {"name": name, "in": "path", "type": "string", "required": True, "options": None, "many": None}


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
            "params": [_path_parameter(p) for p in dict.fromkeys(_PARAMETER.findall(line))],
            "paging": "page" if "$page" in used else "offset" if "$offset" in used else None,
            "max_limit": None,
        }
    if not tables:
        raise ApiError("list at least one endpoint")
    return [tables[name] for name in sorted(tables)]


def _answer(reply: Reply) -> Any:
    """The JSON of a good answer. Raises with what the API said otherwise."""
    if 300 <= reply.status < 400:
        raise ApiError(f"HTTP {reply.status}: the API moved this to {reply.headers.get('location', 'nowhere')}")
    if not 200 <= reply.status < 300:
        wait = reply.headers.get("retry-after", "")
        again = f" Try again {f'in {wait} seconds' if wait.isdigit() else f'after {wait}'}." if wait else ""
        raise ApiError(f"HTTP {reply.status}: {reply.body[:800].decode('utf-8', 'replace')[:200]}{again}")
    try:
        return json.loads(reply.body)
    except ValueError:
        raise ApiError("the answer is not JSON") from None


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
        url = config.base_url.rstrip("/") + target
        return await request(config, "GET", url, timeout, "add the API's limit parameter")

    async def _check(self, config: RestConfig) -> str:
        """Ask the API something; what was asked. Raises when it fails."""
        timeout = query_timeout.get()
        for table in typed_tables(config.endpoints):
            if not table["params"]:
                r, _ = fill_paging(parse_request(table["query"]), 1, 0)
                _answer(await self._get(config, r.target(), timeout))
                return table["name"]
        await self._get(config, "", timeout)
        return config.base_url

    async def test(self, config: RestConfig) -> dict[str, Any]:
        try:
            return {"ok": True, "message": f"Connected — {await self._check(config)} answered"}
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
            return TablesResult(typed_tables(config.endpoints))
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

    async def execute_script(self, config: RestConfig, sql: str, database: str | None) -> list[StatementResult]:
        # Every request reads, so a read-only connection's path serves them all.
        async def run_one(stmt: str) -> StatementResult:
            # A filled $limit stays at 100: many APIs refuse a larger page.
            sized = re.search(r"=\$limit(?=&|\s|$)", stmt) is not None
            r = await self.run_sql(config, stmt, database, SCRIPT_ROW_CAP + (not sized))
            if isinstance(r, Err):
                return StatementResult(stmt, False, message=r.message)
            full = sized and len(r.rows.data) >= SCRIPT_ROW_CAP
            return StatementResult(stmt, True, rows=r.rows, truncated=full)

        return await run_script(sql, run_one, dialect="rest")
