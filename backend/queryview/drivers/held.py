"""A session's connections, kept open between its calls
(docs/architecture/overview.md, "Held connections").

`held(key, open, close, ...)` hands a call the session's idle connection for
`key`, or opens one. While a call uses it nothing is idle, so a concurrent call
opens its own. After a clean call the connection is reset in the background
and put back, unless one is idle there already; after an error or a cancel it
is closed. An idle one is closed after IDLE_SECONDS. With no session (`owner`
unset) every call opens and closes its own."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Coroutine, Hashable
from contextlib import asynccontextmanager, suppress
from contextvars import ContextVar
from typing import Any

IDLE_SECONDS = 300

# The session a driver call runs for, set by the session layer.
owner: ContextVar[str | None] = ContextVar("owner", default=None)

Close = Callable[[Any], Awaitable[None]]
# (loop, session, *key) -> (connection, its close, its idle timer). A
# connection belongs to the loop that opened it.
_idle: dict[tuple[Any, ...], tuple[Any, Close, asyncio.TimerHandle]] = {}
_tasks: set[asyncio.Task[None]] = set()


def _spawn(work: Coroutine[Any, Any, None]) -> None:
    task = asyncio.get_running_loop().create_task(work)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def _quietly(close: Close, conn: Any) -> None:
    with suppress(Exception):
        await close(conn)


def _take(full: tuple[Any, ...]) -> tuple[Any, Close] | None:
    entry = _idle.pop(full, None)
    if entry is None:
        return None
    entry[2].cancel()
    return entry[0], entry[1]


def _expire(full: tuple[Any, ...]) -> None:
    taken = _take(full)
    if taken:
        _spawn(_quietly(taken[1], taken[0]))


async def _put_back(full: tuple[Any, ...], conn: Any, close: Close, reset: Close | None) -> None:
    try:
        if reset:
            await reset(conn)
    except BaseException as e:
        await _quietly(close, conn)
        if not isinstance(e, Exception):
            raise
        return
    if full in _idle:  # a concurrent call's connection got there first
        await _quietly(close, conn)
        return
    _idle[full] = (conn, close, asyncio.get_running_loop().call_later(IDLE_SECONDS, _expire, full))


@asynccontextmanager
async def held(
    key: tuple[Hashable, ...],
    open: Callable[[], Awaitable[Any]],  # noqa: A002
    close: Close,
    reset: Close | None = None,
    alive: Callable[[Any], bool] | None = None,
):
    """A connection for `key`: the session's idle one when `alive` (the server
    may have closed it), else from `open`. `reset` clears what a call left on
    it before the next one; a connection it raises on is closed."""
    sid = owner.get()
    full = (asyncio.get_running_loop(), sid, *key)
    taken = _take(full) if sid else None
    if taken and alive and not alive(taken[0]):
        await _quietly(close, taken[0])
        taken = None
    conn = taken[0] if taken else await open()
    try:
        yield conn
    # shortcut: any error closes it, a SQL typo too; keep it on errors the
    # driver knows leave the connection usable if reconnects after typos show.
    except BaseException:
        await _quietly(close, conn)
        raise
    if sid:
        _spawn(_put_back(full, conn, close, reset))
    else:
        await close(conn)


def drop(sid: str | None = None) -> None:
    """Close the idle connections of session `sid`, or of every session."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:  # no loop: nothing of it is held
        return
    for full in [k for k in _idle if k[0] is loop and sid in (None, k[1])]:
        _expire(full)


async def close_all() -> None:
    """Close every held connection, at shutdown."""
    await asyncio.gather(*_tasks, return_exceptions=True)  # resets on their way back
    drop()
    await asyncio.gather(*_tasks, return_exceptions=True)
