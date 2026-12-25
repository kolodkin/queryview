"""Held connections, against a fake connection that logs what happened to it."""

import asyncio

import pytest

from queryview.drivers import held as held_module
from queryview.drivers.held import close_all, drop, held, owner


class Log:
    def __init__(self):
        self.opened, self.closed, self.resets = 0, [], []

    async def open(self):
        self.opened += 1
        return self.opened

    async def close(self, conn):
        self.closed.append(conn)

    async def reset(self, conn):
        self.resets.append(conn)

    def use(self, key=("db",), **kw):
        return held(key, self.open, self.close, self.reset, **kw)


async def _settle():
    await asyncio.gather(*held_module._tasks)


async def _call(log, sid, key=("db",), **kw):
    owner.set(sid)
    async with log.use(key, **kw) as conn:
        pass
    await _settle()
    return conn


def _run(scenario):
    async def go():
        try:
            return await scenario()
        finally:
            await close_all()

    return asyncio.run(go())


# req: architecture/overview/held-connections
def test_a_sessions_next_call_reuses_its_connection_after_a_reset():
    log = Log()

    async def scenario():
        return await _call(log, "s1"), await _call(log, "s1")

    assert _run(scenario) == (1, 1)
    assert log.opened == 1 and log.resets == [1, 1]
    assert log.closed == [1]  # at shutdown only


# req: architecture/overview/held-connections
def test_sessions_and_keys_never_share_a_connection():
    log = Log()

    async def scenario():
        return [
            await _call(log, "s1", ("db", "read")),
            await _call(log, "s1", ("db", "write")),
            await _call(log, "s2", ("db", "read")),
            await _call(log, "s1", ("db", "read")),
        ]

    assert _run(scenario) == [1, 2, 3, 1]


# req: architecture/overview/held-connections
def test_a_call_without_a_session_opens_and_closes_its_own():
    log = Log()

    async def scenario():
        return await _call(log, None), await _call(log, None)

    assert _run(scenario) == (1, 2)
    assert log.closed == [1, 2] and log.resets == []


# req: architecture/overview/held-busy
def test_a_concurrent_call_opens_its_own_and_only_one_is_kept():
    log = Log()

    async def scenario():
        owner.set("s1")
        async with log.use() as a, log.use() as b:
            assert (a, b) == (1, 2)
        await _settle()
        return await _call(log, "s1")

    assert _run(scenario) in (1, 2)
    assert log.opened == 2 and len(log.closed) == 2  # the spare, then the kept one at shutdown


# req: architecture/overview/held-dropped
@pytest.mark.parametrize("error", [ValueError("syntax"), asyncio.CancelledError()])
def test_an_error_or_a_cancel_closes_the_connection(error):
    log = Log()

    async def scenario():
        owner.set("s1")
        with pytest.raises(type(error)):
            async with log.use():
                raise error
        return await _call(log, "s1")

    assert _run(scenario) == 2
    assert log.closed[0] == 1 and 1 not in log.resets


# req: architecture/overview/held-dropped
def test_a_connection_the_server_closed_or_that_fails_its_reset_is_replaced():
    log = Log()

    async def scenario():
        first = await _call(log, "s1")
        second = await _call(log, "s1", alive=lambda conn: False)

        async def broken(conn):
            raise OSError("gone")

        owner.set("s1")
        async with held(("db",), log.open, log.close, broken):
            pass
        await _settle()
        return first, second, await _call(log, "s1")

    assert _run(scenario) == (1, 2, 3)
    assert log.closed[:2] == [1, 2]


# req: architecture/overview/held-dropped
def test_an_idle_connection_is_closed_after_the_idle_time_or_when_its_session_goes(monkeypatch):
    log = Log()
    monkeypatch.setattr(held_module, "IDLE_SECONDS", 0.01)

    async def scenario():
        await _call(log, "s1")
        await asyncio.sleep(0.05)
        await _settle()
        assert log.closed == [1]
        monkeypatch.setattr(held_module, "IDLE_SECONDS", 300)
        await _call(log, "s1")
        await _call(log, "s2")
        drop("s1")
        await _settle()
        assert log.closed == [1, 2]
        return await _call(log, "s2")

    assert _run(scenario) == 3


# req: architecture/overview/held-dropped
def test_a_connection_in_use_when_its_session_goes_is_closed_after_the_call():
    log = Log()

    async def scenario():
        owner.set("s1")
        async with log.use():
            drop("s1")
        await _settle()
        assert log.closed == [1]
        return await _call(log, "s1")  # the session's later calls hold one again

    assert _run(scenario) == 2


# req: architecture/overview/held-dropped
def test_a_session_keeps_a_bounded_number_of_idle_connections(monkeypatch):
    log = Log()
    monkeypatch.setattr(held_module, "MAX_IDLE", 2)

    async def scenario():
        for database in ("a", "b", "c"):
            await _call(log, "s1", (database,))
        await _settle()
        assert log.closed == [1]  # the longest idle
        return await _call(log, "s1", ("c",))

    assert _run(scenario) == 3


# req: architecture/overview/held-dropped
def test_a_connection_idle_past_the_idle_time_by_the_wall_clock_is_replaced(monkeypatch):
    log = Log()

    async def scenario():
        first = await _call(log, "s1")
        now = held_module.time.time()
        # The machine slept: the idle timer's clock stood still, the wall clock did not.
        monkeypatch.setattr(held_module.time, "time", lambda: now + held_module.IDLE_SECONDS + 1)
        return first, await _call(log, "s1")

    assert _run(scenario) == (1, 2)
    assert log.closed[0] == 1


# req: architecture/overview/held-dropped
def test_a_reset_that_does_not_end_closes_the_connection(monkeypatch):
    log = Log()
    monkeypatch.setattr(held_module, "RESET_SECONDS", 0.01)

    async def stuck(conn):
        await asyncio.sleep(60)

    async def scenario():
        owner.set("s1")
        async with held(("db",), log.open, log.close, stuck):
            pass
        await _settle()
        assert log.closed == [1]

    _run(scenario)
