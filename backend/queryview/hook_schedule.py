"""Run saved hooks on their schedule. One task, started in the app's lifespan,
ticks every TICK_SECONDS; each tick reads every workspace's hooks and runs the
due ones one after another. How each last ended is kept in memory only. See
docs/architecture/hooks.md, "The schedule"."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any

from . import hook_run, hooks, workspaces

log = logging.getLogger(__name__)

TICK_SECONDS = 5


@dataclass
class _Last:
    updated_at: int  # the hook's updated_at when it ran
    at: float  # when it ran, seconds
    workspace: str
    value: str | None = None
    error: str | None = None


_last: dict[tuple[int, str], _Last] = {}


def _due(h: dict[str, Any], last: _Last | None, now: float) -> bool:
    return last is None or last.updated_at != h["updated_at"] or now - last.at >= h["every"]


async def _run_one(h: dict[str, Any], now: float) -> _Last:
    last = _Last(h["updated_at"], now, h["workspace"])
    try:
        last.value = await hook_run.run_script(h["script"], h["env"], hook_run.make_host())
        await workspaces.store_value(h["workspace"], h["name"], last.value)
    except Exception as e:  # anything one hook does must not stop the others
        last.value, last.error = None, str(e) or type(e).__name__
    return last


async def tick(now: float | None = None) -> None:
    """Run every due hook, one after another."""
    now = time.time() if now is None else now
    saved = await hooks.all_hooks()
    keys = {(h["workspace_id"], h["name"]) for h in saved}
    for key in [k for k in _last if k not in keys]:  # deleted or renamed
        del _last[key]
    for h in saved:
        key = (h["workspace_id"], h["name"])
        last = _last.get(key)
        if _due(h, last, now):
            _last[key] = await _run_one(h, now)
        elif last is not None:
            last.workspace = h["workspace"]  # follows a renamed workspace


def status(workspace_id: int, name: str) -> dict[str, Any] | None:
    """How the hook's last scheduled run ended: `{at, value}` or `{at, error}`, `at` in unix ms."""
    last = _last.get((workspace_id, name))
    if last is None:
        return None
    ended = {"error": last.error} if last.error is not None else {"value": last.value}
    return {"at": int(last.at * 1000), **ended}


def errors(workspace: str) -> dict[str, str]:
    """Hook name to error, for the workspace's hooks whose last run failed."""
    return {name: last.error for (_, name), last in _last.items() if last.workspace == workspace and last.error}


def forget() -> None:
    _last.clear()


async def run_forever() -> None:
    while True:
        try:
            await tick()
        except Exception:
            # Reading the hooks failed: log it and try again next tick.
            log.exception("hook schedule tick failed")
        await asyncio.sleep(TICK_SECONDS)
