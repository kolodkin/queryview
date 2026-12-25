"""A session's connections, kept open between its calls
(docs/architecture/overview.md, "Held connections").

`held(key, open, close, ...)` hands a call the session's idle connection for
`key`, or opens one. While a call uses it nothing is idle, so a concurrent call
opens its own. After a clean call the connection is reset in the background
and put back, unless one is idle there already; after an error or a cancel it
is closed, as it is when its session was dropped meanwhile or its reset takes
over RESET_SECONDS. An idle one is
closed after IDLE_SECONDS, and a session keeps at most MAX_IDLE of them. With
no session (`owner` unset) every call opens and closes its own."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Coroutine, Hashable
from contextlib import asynccontextmanager, suppress
from contextvars import ContextVar
from typing import Any, NamedTuple

# Under the idle time a load balancer or NAT drops a quiet connection after
# without a word (four minutes is common): that one would look open and hang.
IDLE_SECONDS = 120
RESET_SECONDS = 10  # a reset on a dead link would otherwise never end
MAX_IDLE = 6  # per session: each database visited would otherwise leave its own

# The session a driver call runs for, set by the session layer.
owner: ContextVar[str | None] = ContextVar("owner", default=None)

Close = Callable[[Any], Awaitable[None]]


class _Idle(NamedTuple):
    conn: Any
    close: Close
    timer: asyncio.TimerHandle
    since: float  # wall time


# By (loop, session, *key): a connection belongs to the loop that opened it.
_idle: dict[tuple[Any, ...], _Idle] = {}
_tasks: set[asyncio.Task[None]] = set()
# How often each session was dropped: a call that began before a drop closes its connection.
# shortcut: one int per session ever dropped, never forgotten; prune if sessions churn by the million.
_drops: dict[str, int] = {}


def _spawn(work: Coroutine[Any, Any, None]) -> None:
    task = asyncio.get_running_loop().create_task(work)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def _quietly(close: Close, conn: Any) -> None:
    with suppress(Exception):
        await close(conn)


def _take(full: tuple[Any, ...]) -> _Idle | None:
    entry = _idle.pop(full, None)
    if entry:
        entry.timer.cancel()
    return entry


def _expire(full: tuple[Any, ...]) -> None:
    taken = _take(full)
    if taken:
        _spawn(_quietly(taken.close, taken.conn))


async def _put_back(full: tuple[Any, ...], conn: Any, close: Close, reset: Close | None, drops: int) -> None:
    def wanted() -> bool:
        # Not when a concurrent call's connection got there first, or the session went meanwhile.
        return full not in _idle and _drops.get(full[1], 0) == drops

    kept = False
    try:
        if wanted():  # asked before the reset too: it is round trips
            if reset:
                await asyncio.wait_for(reset(conn), RESET_SECONDS)
            if wanted():
                timer = asyncio.get_running_loop().call_later(IDLE_SECONDS, _expire, full)
                _idle[full] = _Idle(conn, close, timer, time.time())
                kept = True
    except Exception:  # noqa: BLE001 - a connection its reset fails on is closed
        pass
    finally:
        if not kept:
            await _quietly(close, conn)
    mine = [k for k in _idle if k[:2] == full[:2]]
    if len(mine) > MAX_IDLE:
        _expire(mine[0])  # the longest idle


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
    drops = _drops.get(sid or "", 0)
    full = (asyncio.get_running_loop(), sid, *key)
    taken = _take(full) if sid else None
    # The idle timer's clock stops while the machine sleeps, and the link is gone by
    # the time it wakes: the wall clock tells.
    if taken and (time.time() - taken.since > IDLE_SECONDS or (alive and not alive(taken.conn))):
        await _quietly(close, taken.conn)
        taken = None
    conn = taken.conn if taken else await open()
    try:
        yield conn
    # shortcut: any error closes it, a SQL typo too; keep it on errors the
    # driver knows leave the connection usable if reconnects after typos show.
    except BaseException:
        await _quietly(close, conn)
        raise
    if sid:
        _spawn(_put_back(full, conn, close, reset, drops))
    else:
        await close(conn)


def drop(sid: str | None = None) -> None:
    """Close the idle connections of session `sid`, or of every session."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:  # no loop: nothing of it is held
        return
    if sid:
        _drops[sid] = _drops.get(sid, 0) + 1
    for full in [k for k in _idle if k[0] is loop and sid in (None, k[1])]:
        _expire(full)


async def close_all() -> None:
    """Close every held connection, at shutdown."""
    await asyncio.gather(*_tasks, return_exceptions=True)  # resets on their way back
    drop()
    await asyncio.gather(*_tasks, return_exceptions=True)
