"""What the drivers of HTTP APIs (GraphQL, REST) share: the sign-in, a capped
request that follows no redirect, and turning an answer's list of objects into
rows (docs/specs/graphql.md, docs/specs/rest.md)."""

from __future__ import annotations

import json as jsonlib
import time
from contextlib import nullcontext
from typing import Any, NamedTuple, Protocol

import httpx

from .base import Column, QueryRows, build_order_by, error_message, resend_once, shared_client, to_csv, to_json_value

MAX_RESPONSE_BYTES = 20 * 1024 * 1024


class Auth(Protocol):
    """The sign-in fields of a driver's config: a header and its value, or with
    `token_url` the OAuth client whose secret `password` is."""

    @property
    def header(self) -> str: ...
    @property
    def password(self) -> str: ...
    @property
    def token_url(self) -> str: ...
    @property
    def client_id(self) -> str: ...
    @property
    def scope(self) -> str: ...
    @property
    def audience(self) -> str: ...


class Reply(NamedTuple):
    status: int
    headers: httpx.Headers
    body: bytes


class ApiError(Exception):
    """A failure whose message is already what the user should read."""


def message(e: BaseException) -> str:
    return str(e) if isinstance(e, ApiError) else error_message(e)


# OAuth access tokens, in process memory only: (token URL, client ID, scope,
# audience) -> (token, the monotonic time it stops being reused).
TOKENS: dict[tuple[str, ...], tuple[str, float]] = {}


async def access_token(auth: Auth, timeout: float, fresh: bool = False) -> str:
    """The client-credentials access token for `auth`, from memory unless
    `fresh` or within 30 seconds of expiring."""
    key = (auth.token_url, auth.client_id, auth.password, auth.scope, auth.audience)
    held = TOKENS.get(key)
    if held and not fresh and held[1] > time.monotonic():
        return held[0]
    form = {"grant_type": "client_credentials", "client_id": auth.client_id, "client_secret": auth.password}
    form |= {k: v for k, v in (("scope", auth.scope), ("audience", auth.audience)) if v}
    r = await resend_once(lambda: shared_client().post(auth.token_url, data=form, timeout=timeout))
    try:
        answer = r.json()
        token = answer["access_token"]
    except (ValueError, KeyError, TypeError):
        token = None
    if r.status_code != 200 or not isinstance(token, str):
        raise ApiError(f"token request failed: HTTP {r.status_code}")
    lifetime = answer.get("expires_in")
    TOKENS[key] = (token, time.monotonic() + (lifetime if isinstance(lifetime, (int, float)) else 3600) - 30)
    return token


async def _send(
    auth: Auth | None,
    method: str,
    url: str,
    timeout: float,
    too_large: str,
    json: Any,
    fresh: bool,
    client: httpx.AsyncClient,
) -> Reply:
    """One request, its body read as it arrives and abandoned past MAX_RESPONSE_BYTES."""
    headers = {}
    if auth and auth.token_url:
        headers = {"Authorization": f"Bearer {await access_token(auth, timeout, fresh)}"}
    elif auth and auth.password:
        headers = {auth.header: auth.password}
    body = bytearray()
    async with client.stream(method, url, json=json, headers=headers, timeout=timeout) as r:
        async for chunk in r.aiter_bytes():
            body += chunk
            if len(body) > MAX_RESPONSE_BYTES:
                raise ApiError(f"response over {MAX_RESPONSE_BYTES // 2**20} MB: {too_large}")
        return Reply(r.status_code, r.headers, bytes(body))


async def request(
    auth: Auth | None, method: str, url: str, timeout: float, too_large: str, json: Any = None, safe: bool = True
) -> Reply:
    """The answer to one request; `auth` None sends no credentials, and a
    redirect is an answer, not followed. `too_large` ends the size error with the
    fix. An OAuth client answered 401 signs in afresh and asks once more."""
    # A write is not sent again, so not on a kept-alive connection the server
    # may be closing either: it gets its own.
    async with nullcontext(shared_client()) if safe else httpx.AsyncClient() as client:
        reply = await resend_once(lambda: _send(auth, method, url, timeout, too_large, json, False, client), safe)
        if reply.status == 401 and auth and auth.token_url:
            reply = await _send(auth, method, url, timeout, too_large, json, True, client)
    return reply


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


def table_of(items: list[Any]) -> QueryRows:
    """A row per object: its keys are the columns, in first-seen order, a column
    typed after its first non-null value."""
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
    return (1, 0, jsonlib.dumps(v, ensure_ascii=False, sort_keys=True))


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


def csv_of(rows: QueryRows) -> str:
    """CSV text, a nested value as JSON."""
    cells = [[jsonlib.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v for v in r] for r in rows.data]
    return to_csv([c.name for c in rows.meta], cells)
