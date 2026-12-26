"""A session's connections, kept open between its calls
(docs/architecture/connections.md, "Held connections";
docs/designs/held_connections.md).

A driver describes each connection it wants held as a `Held`: how to open,
close, reset and test it. `connections`, the one `Holder`, keeps them: a call
gets its session's idle connection for an equal `Held`, or a new one. While a
call uses it nothing is idle, so a concurrent call opens its own. After a
clean call the connection is reset in the background and put back, unless one
is idle there already; after an error or a cancel it is closed, as it is when
its session was dropped meanwhile or its reset takes over RESET_SECONDS. An
idle one is closed after IDLE_SECONDS, and a session keeps at most MAX_IDLE of
them. With no session (`owner` unset) every call opens and closes its own."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Coroutine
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


class Held:
    """One connection a session may hold. A driver subclasses it as a frozen
    dataclass of what tells two connections apart (config, database, timeout,
    read or script): calls with equal ones share a held connection."""

    async def open(self) -> Any:
        raise NotImplementedError

    async def close(self, conn: Any) -> None:
        await conn.close()

    async def reset(self, conn: Any) -> None:
        """Leave nothing of a call on `conn` before the next one uses it; one
        this raises on is closed instead of held."""

    def alive(self, conn: Any) -> bool:
        """False when the server is known to have closed `conn`."""
        return True

    def pins(self, database: str) -> bool:
        """Whether an idle connection of this kind keeps `database` from being dropped."""
        return False


class _Idle(NamedTuple):
    conn: Any
    timer: asyncio.TimerHandle
    since: float  # wall time


class Holder:
    def __init__(self) -> None:
        # By (loop, session, Held): a connection belongs to the loop that opened it.
        self._idle: dict[tuple[Any, str, Held], _Idle] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        # How often each session was dropped: a call that began before a drop closes its connection.
        # shortcut: one int per session ever dropped, never forgotten; prune if sessions churn by the million.
        self._drops: dict[str, int] = {}

    def _spawn(self, work: Coroutine[Any, Any, None]) -> None:
        task = asyncio.get_running_loop().create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _take(self, key: tuple[Any, str, Held]) -> _Idle | None:
        entry = self._idle.pop(key, None)
        if entry:
            entry.timer.cancel()
        return entry

    def _expire(self, key: tuple[Any, str, Held]) -> None:
        taken = self._take(key)
        if taken:
            self._spawn(_quietly(key[2], taken.conn))

    async def _put_back(self, key: tuple[Any, str, Held], conn: Any, drops: int) -> None:
        def wanted() -> bool:
            # Not when a concurrent call's connection got there first, or the session went meanwhile.
            return key not in self._idle and self._drops.get(key[1], 0) == drops

        kept = False
        try:
            if wanted():  # asked before the reset too: it is round trips
                await asyncio.wait_for(key[2].reset(conn), RESET_SECONDS)
                if wanted():
                    timer = asyncio.get_running_loop().call_later(IDLE_SECONDS, self._expire, key)
                    self._idle[key] = _Idle(conn, timer, time.time())
                    kept = True
        except Exception:  # noqa: BLE001 - a connection its reset fails on is closed
            pass
        finally:
            if not kept:
                await _quietly(key[2], conn)
        mine = [k for k in self._idle if k[:2] == key[:2]]
        if len(mine) > MAX_IDLE:
            self._expire(mine[0])  # the longest idle

    @asynccontextmanager
    async def use(self, kind: Held):
        """A connection of this `kind`: the session's idle one, else a new one."""
        sid = owner.get()
        if not sid:
            conn = await kind.open()
            try:
                yield conn
            finally:
                await kind.close(conn)
            return
        drops = self._drops.get(sid, 0)
        key = (asyncio.get_running_loop(), sid, kind)
        taken = self._take(key)
        # The idle timer's clock stops while the machine sleeps, and the link is gone by
        # the time it wakes: the wall clock tells.
        if taken and (time.time() - taken.since > IDLE_SECONDS or not kind.alive(taken.conn)):
            await _quietly(kind, taken.conn)
            taken = None
        conn = taken.conn if taken else await kind.open()
        try:
            yield conn
        # shortcut: any error closes it, a SQL typo too; keep it on errors the
        # driver knows leave the connection usable if reconnects after typos show.
        except BaseException:
            await _quietly(kind, conn)
            raise
        self._spawn(self._put_back(key, conn, drops))

    def drop(self, sid: str | None = None, database: str | None = None) -> None:
        """Close the idle connections of session `sid`, or of every session;
        with `database`, only those that pin it. One in use is closed after its call."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:  # no loop: nothing of it is held
            return
        if sid:
            self._drops[sid] = self._drops.get(sid, 0) + 1
        for key in list(self._idle):
            if key[0] is loop and sid in (None, key[1]) and (database is None or key[2].pins(database)):
                self._expire(key)

    async def close_all(self) -> None:
        """Close every held connection, at shutdown."""
        await asyncio.gather(*self._tasks, return_exceptions=True)  # resets on their way back
        self.drop()
        await asyncio.gather(*self._tasks, return_exceptions=True)


async def _quietly(kind: Held, conn: Any) -> None:
    with suppress(Exception):
        await kind.close(conn)


connections = Holder()
