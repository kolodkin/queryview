"""Run one hook script in a Monty sandbox and return its value.

The script defines `async def hook()`; a run feeds it followed by
`await hook()` to a Monty worker process of its own, with the limits below,
an environment holding only what `HOOK_ENV_VARS` and the hook's `env` both
name, and the host functions the caller passes. It has no file, socket or
process of the server. See docs/designs/hooks.md, "The sandbox".
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

import pydantic_monty as pm

from .dashboard_queries import value_error

CPU_SECONDS = 10
MEMORY_BYTES = 64 * 1024 * 1024
HOST_CALLS = 100
RUN_SECONDS = 60

Host = Mapping[str, Callable[..., Awaitable[Any]]]


class HookError(Exception):
    """A run that produced no value; the message is one line for the user."""


def allowed_env(names: list[str]) -> dict[str, str]:
    """The variables `names` asks for, each of which `HOOK_ENV_VARS` must list;
    one the server does not set is left out, so it reads as unset."""
    allowed = {n.strip() for n in os.environ.get("HOOK_ENV_VARS", "").split(",")} - {""}
    for name in names:
        if name not in allowed:
            raise HookError(f"{name} is not in HOOK_ENV_VARS")
    return {n: os.environ[n] for n in names if n in os.environ}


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
                print_callback=pm.CollectString(max_bytes=1024),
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
