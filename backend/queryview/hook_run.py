"""Run one hook script in a Monty sandbox and return its value.

The script defines `async def hook()`; a run feeds it followed by
`await hook()` to a Monty worker process of its own, with the limits below,
an environment holding only what `HOOK_ENV_VARS` and the hook's `env` both
name, and the host functions the caller passes (`make_host`: `query` and
`fetch`). It has no file, socket or process of the server. See
docs/architecture/hooks.md, "The sandbox" and "What a script can call".
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Awaitable, Callable, Mapping
from typing import Any
from urllib.parse import urlsplit

import httpx
import pydantic_monty as pm

from .connect import saved_target
from .dashboard_queries import value_error
from .drivers import DRIVERS
from .drivers.base import DriverConfig, Err, RowsResult

CPU_SECONDS = 10
MEMORY_BYTES = 64 * 1024 * 1024
HOST_CALLS = 100
RUN_SECONDS = 60
QUERY_ROWS = 1000
FETCH_BYTES = 1_000_000
FETCH_SECONDS = 10

Host = Mapping[str, Callable[..., Awaitable[Any]]]


class HookError(Exception):
    """A run that produced no value; the message is one line for the user."""


def allowed_env(names: list[str]) -> dict[str, str]:
    """The variables `names` asks for, each of which `HOOK_ENV_VARS` must list;
    one the server does not set is left out, so it reads as unset."""
    allowed = _names("HOOK_ENV_VARS")
    for name in names:
        if name not in allowed:
            raise HookError(f"{name} is not in HOOK_ENV_VARS")
    return {n: os.environ[n] for n in names if n in os.environ}


def _names(var: str) -> set[str]:
    return {n.strip() for n in os.environ.get(var, "").split(",")} - {""}


def make_host(
    transport: httpx.AsyncBaseTransport | None = None,
    refusal: Callable[[str, DriverConfig], str | None] | None = None,
) -> Host:
    """The functions a script can call. A refusal raises in the script.
    `transport` replaces the network in tests; `refusal` says why `query` may
    not use a connection's (type, config), None when it may."""

    async def query(connection: object, query: object, database: object = None) -> list[list[Any]]:
        if not isinstance(connection, str) or not isinstance(query, str):
            raise TypeError("query(connection, query) takes two strings")
        if database is not None and not isinstance(database, str):
            raise TypeError("query's database is a string")
        target = await saved_target(connection, database)
        if len(target) == 2:
            raise RuntimeError(target[1])
        conn_type, config, db = target
        if refusal is not None and (why := refusal(conn_type, config)):
            raise RuntimeError(why)
        result = await DRIVERS[conn_type].run_sql(config, query.rstrip().rstrip(";"), db, QUERY_ROWS)
        if isinstance(result, Err):
            raise RuntimeError(result.message)
        if not isinstance(result, RowsResult):
            raise RuntimeError("query returned no rows")
        return result.rows.data

    async def fetch(url: object, params: object = None, headers: object = None) -> Any:
        if not isinstance(url, str):
            raise TypeError("fetch(url) takes a string")
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError(f"not an http(s) URL: {url[:200]}")
        if parts.hostname not in _names("HOOK_FETCH_HOSTS"):
            raise RuntimeError(f"{parts.hostname} is not in HOOK_FETCH_HOSTS")
        if params is not None and not isinstance(params, dict):
            raise TypeError("fetch's params is a dict")
        if headers is not None and not isinstance(headers, dict):
            raise TypeError("fetch's headers is a dict")
        try:
            async with (
                asyncio.timeout(FETCH_SECONDS),  # the whole request; httpx's own timeout is per read
                httpx.AsyncClient(transport=transport, follow_redirects=False, timeout=FETCH_SECONDS) as client,
                client.stream("GET", url, params=params, headers=headers) as r,
            ):
                if r.is_redirect:
                    raise RuntimeError("redirect is not followed")
                if not r.is_success:
                    raise RuntimeError(f"HTTP {r.status_code}")
                body = bytearray()
                async for chunk in r.aiter_bytes():
                    body += chunk
                    if len(body) > FETCH_BYTES:
                        raise RuntimeError("response is larger than 1 MB")
                content_type = r.headers.get("content-type", "")
        except (httpx.HTTPError, TimeoutError) as e:
            raise RuntimeError(f"fetch failed: {type(e).__name__}") from None
        text = body.decode(errors="replace")
        return json.loads(text) if "json" in content_type else text

    return {"query": query, "fetch": fetch}


def _last_line(e: Exception) -> str:
    lines = [line.strip() for line in str(e).splitlines() if line.strip()]
    return lines[-1] if lines else type(e).__name__


async def run_script(script: str, env: list[str], host: Host) -> str:
    environ = allowed_env(env)
    limits = pm.ResourceLimits(max_feed_duration_secs=CPU_SECONDS, max_memory=MEMORY_BYTES, max_suspensions=HOST_CALLS)
    try:
        async with pm.AsyncMonty(max_processes=1) as pool, pool.checkout(limits=limits) as session:
            feed = session.feed_run(
                script + "\nawait hook()",
                external_lookup=dict(host),
                os=pm.OSAccess(environ=environ),
                print_callback=lambda _stream, _text: None,
            )
            value = await asyncio.wait_for(feed, RUN_SECONDS)
    except TimeoutError:
        raise HookError(f"ran longer than {RUN_SECONDS} s") from None
    except pm.MontyError as e:
        raise HookError(_last_line(e)) from None
    if not isinstance(value, str):
        raise HookError("hook() must return a string")
    if why := value_error(value):
        raise HookError(why)
    return value
