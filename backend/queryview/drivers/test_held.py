"""Held connections, against a fake connection kind that logs what happened to it."""

import asyncio
from dataclasses import dataclass, field

import pytest

from queryview.drivers import held as held_module
from queryview.drivers.held import Held, Holder, owner


class Log:
    def __init__(self):
        self.opened, self.closed, self.resets = 0, [], []


@dataclass(frozen=True)
class Fake(Held):
    """A connection is its number, in the order opened."""

    log: Log = field(compare=False)
    name: str = "db"
    server_closed: bool = field(default=False, compare=False)
    reset_error: Exception | None = field(default=None, compare=False)
    reset_seconds: float = field(default=0, compare=False)

    async def open(self):
        self.log.opened += 1
        return self.log.opened

    async def close(self, conn):
        self.log.closed.append(conn)

    async def reset(self, conn):
        await asyncio.sleep(self.reset_seconds)
        if self.reset_error:
            raise self.reset_error
        self.log.resets.append(conn)

    def alive(self, conn):
        return not self.server_closed

    def pins(self, database):
        return database == self.name


async def _settle(holder):
    await asyncio.gather(*holder._tasks)


async def _call(holder, log, sid, name="db", **kw):
    owner.set(sid)
    async with holder.use(Fake(log, name, **kw)) as conn:
        pass
    await _settle(holder)
    return conn


def _run(scenario):
    """`scenario(holder, log)` on a holder of its own, closed after."""
    log = Log()

    async def go():
        holder = Holder()
        try:
            return await scenario(holder, log)
        finally:
            await holder.close_all()

    return asyncio.run(go()), log


# req: architecture/connections/held-connections
def test_a_sessions_next_call_reuses_its_connection_after_a_reset():
    async def scenario(holder, log):
        return await _call(holder, log, "s1"), await _call(holder, log, "s1")

    got, log = _run(scenario)
    assert got == (1, 1) and log.opened == 1 and log.resets == [1, 1]
    assert log.closed == [1]  # at shutdown only


# req: architecture/connections/held-connections
def test_sessions_and_kinds_never_share_a_connection():
    async def scenario(holder, log):
        return [
            await _call(holder, log, "s1", "read"),
            await _call(holder, log, "s1", "write"),
            await _call(holder, log, "s2", "read"),
            await _call(holder, log, "s1", "read"),
        ]

    assert _run(scenario)[0] == [1, 2, 3, 1]


# req: architecture/connections/held-connections
def test_a_call_without_a_session_opens_and_closes_its_own():
    async def scenario(holder, log):
        return await _call(holder, log, None), await _call(holder, log, None)

    got, log = _run(scenario)
    assert got == (1, 2) and log.closed == [1, 2] and log.resets == []


# req: architecture/connections/held-busy
def test_a_concurrent_call_opens_its_own_and_only_one_is_kept():
    async def scenario(holder, log):
        owner.set("s1")
        async with holder.use(Fake(log)) as a, holder.use(Fake(log)) as b:
            assert (a, b) == (1, 2)
        await _settle(holder)
        return await _call(holder, log, "s1")

    got, log = _run(scenario)
    assert got in (1, 2)
    assert log.opened == 2 and len(log.closed) == 2  # the spare, then the kept one at shutdown


# req: architecture/connections/held-dropped
@pytest.mark.parametrize("error", [ValueError("syntax"), asyncio.CancelledError()])
def test_an_error_or_a_cancel_closes_the_connection(error):
    async def scenario(holder, log):
        owner.set("s1")
        with pytest.raises(type(error)):
            async with holder.use(Fake(log)):
                raise error
        return await _call(holder, log, "s1")

    got, log = _run(scenario)
    assert got == 2 and log.closed[0] == 1 and 1 not in log.resets


# req: architecture/connections/held-dropped
def test_a_connection_the_server_closed_or_that_fails_its_reset_is_replaced():
    async def scenario(holder, log):
        first = await _call(holder, log, "s1")
        second = await _call(holder, log, "s1", server_closed=True)
        third = await _call(holder, log, "s2", reset_error=OSError("gone"))
        return first, second, third, await _call(holder, log, "s2")

    got, log = _run(scenario)
    assert got == (1, 2, 3, 4) and log.closed[:2] == [1, 3]


# req: architecture/connections/held-dropped
def test_a_reset_that_does_not_end_closes_the_connection(monkeypatch):
    monkeypatch.setattr(held_module, "RESET_SECONDS", 0.01)

    async def scenario(holder, log):
        await _call(holder, log, "s1", reset_seconds=60)
        return list(log.closed)

    assert _run(scenario)[0] == [1]


# req: architecture/connections/held-dropped
def test_an_idle_connection_is_closed_after_the_idle_time_or_when_its_session_goes(monkeypatch):
    monkeypatch.setattr(held_module, "IDLE_SECONDS", 0.01)

    async def scenario(holder, log):
        await _call(holder, log, "s1")
        await asyncio.sleep(0.05)
        await _settle(holder)
        assert log.closed == [1]
        monkeypatch.setattr(held_module, "IDLE_SECONDS", 300)
        await _call(holder, log, "s1")
        await _call(holder, log, "s2")
        holder.drop("s1")
        await _settle(holder)
        assert log.closed == [1, 2]
        return await _call(holder, log, "s2")

    assert _run(scenario)[0] == 3


# req: architecture/connections/held-dropped
def test_a_connection_idle_past_the_idle_time_by_the_wall_clock_is_replaced(monkeypatch):
    async def scenario(holder, log):
        first = await _call(holder, log, "s1")
        now = held_module.time.time()
        # The machine slept: the idle timer's clock stood still, the wall clock did not.
        monkeypatch.setattr(held_module.time, "time", lambda: now + held_module.IDLE_SECONDS + 1)
        return first, await _call(holder, log, "s1")

    got, log = _run(scenario)
    assert got == (1, 2) and log.closed[0] == 1


# req: architecture/connections/held-dropped
def test_a_connection_in_use_when_its_session_goes_is_closed_after_the_call():
    async def scenario(holder, log):
        owner.set("s1")
        async with holder.use(Fake(log)):
            holder.drop("s1")
        await _settle(holder)
        assert log.closed == [1]
        return await _call(holder, log, "s1")  # the session's later calls hold one again

    assert _run(scenario)[0] == 2


# req: architecture/connections/held-dropped
def test_dropping_a_database_closes_only_the_connections_that_pin_it():
    async def scenario(holder, log):
        await _call(holder, log, "s1", "sales")
        await _call(holder, log, "s1", "staging")
        holder.drop("s1", "sales")
        await _settle(holder)
        assert log.closed == [1]
        return await _call(holder, log, "s1", "staging")

    assert _run(scenario)[0] == 2


# req: architecture/connections/held-dropped
def test_a_session_keeps_a_bounded_number_of_idle_connections(monkeypatch):
    monkeypatch.setattr(held_module, "MAX_IDLE", 2)

    async def scenario(holder, log):
        for database in ("a", "b", "c"):
            await _call(holder, log, "s1", database)
        await _settle(holder)
        assert log.closed == [1]  # the longest idle
        return await _call(holder, log, "s1", "c")

    assert _run(scenario)[0] == 3
