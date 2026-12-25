import asyncio
import os
import sqlite3
import subprocess

import httpx
import pytest
from fastapi.testclient import TestClient

from . import hook_run, sessions
from .conftest import app
from .dashboard_params import MAX_TEXT_PARAM


def _run(coro):
    return asyncio.run(coro)


def run(script, env=(), host=None):
    return _run(hook_run.run_script(script, list(env), host or {}))


def fails(script, **kw):
    with pytest.raises(hook_run.HookError) as e:
        run(script, **kw)
    return str(e.value)


OK = 'async def hook():\n    return "alpha,beta"\n'


# req: hooks, value, text
def test_returns_the_scripts_value():
    assert run(OK) == "alpha,beta"


# req: hooks, value, text
# req: hooks, value, invalid
@pytest.mark.parametrize(
    "body, said",
    [
        ("    return 5", "hook() must return a string"),
        ("    pass", "hook() must return a string"),
        (f'    return "x" * {MAX_TEXT_PARAM + 1}', f"at most {MAX_TEXT_PARAM} characters"),
    ],
)
def test_a_value_that_is_not_a_short_string_fails(body, said):
    assert said in fails("async def hook():\n" + body + "\n")


# req: hooks, value, invalid
def test_a_script_without_an_async_hook_fails_in_one_line():
    for script in ("x = 1\n", 'def hook():\n    return "a"\n', "async def hook(:\n"):
        assert "\n" not in fails(script)


# req: hooks, sandbox, no io
@pytest.mark.parametrize(
    "body",
    [
        'open("/etc/passwd").read()',
        'open("/proc/self/environ").read()',
        '__import__("socket")',
    ],
)
def test_the_server_is_out_of_reach(body):
    fails(f"async def hook():\n    return str({body})\n")


# req: hooks, sandbox, modules
@pytest.mark.parametrize("module", ["socket", "subprocess", "ctypes"])
def test_io_modules_do_not_exist(module):
    assert "ModuleNotFoundError" in fails(f"import {module}\n" + OK)


def _children():
    """The PIDs of this process's children, `ps` itself left out."""
    with subprocess.Popen(["ps", "-A", "-o", "pid=,ppid="], stdout=subprocess.PIPE, text=True) as ps:
        rows = [line.split() for line in ps.communicate()[0].splitlines()]
    return {int(pid) for pid, ppid in rows if int(ppid) == os.getpid()} - {ps.pid}


# req: hooks, sandbox, process
def test_each_run_has_a_worker_process_that_ends_with_it():
    before, workers = _children(), []

    async def look():
        workers.append(_children() - before)

    script = "async def hook():\n    await look()\n    return ''\n"
    for _ in range(2):
        run(script, host={"look": look})
        assert not workers[-1] & _children()
    assert workers[0] and workers[1] and not workers[0] & workers[1]


# req: hooks, sandbox, print
def test_print_output_is_dropped(capfd):
    assert run('async def hook():\n    print("noise" * 1000)\n    return "alpha"\n') == "alpha"
    assert capfd.readouterr() == ("", "")


# req: hooks, limits, cpu
def test_an_endless_loop_is_stopped(monkeypatch):
    monkeypatch.setattr(hook_run, "CPU_SECONDS", 1)
    assert "TimeoutError" in fails("async def hook():\n    while True:\n        pass\n")


# req: hooks, limits, memory
def test_a_memory_bomb_is_stopped():
    bomb = 'async def hook():\n    xs = []\n    while True:\n        xs.append("x" * 1_000_000)\n'
    assert "MemoryError" in fails(bomb)


# req: hooks, limits, calls
def test_host_calls_are_capped(monkeypatch):
    monkeypatch.setattr(hook_run, "HOST_CALLS", 3)

    async def one():
        return 1

    script = "async def hook():\n    for _ in range(9):\n        await one()\n    return ''\n"
    assert "suspension limit" in fails(script, host={"one": one})


# req: hooks, limits, time
def test_a_run_that_waits_too_long_is_stopped(monkeypatch):
    monkeypatch.setattr(hook_run, "RUN_SECONDS", 1)

    async def slow():
        await asyncio.sleep(30)

    assert "1 s" in fails("async def hook():\n    await slow()\n    return ''\n", host={"slow": slow})


READ = (
    "import os\nasync def hook():\n"
    '    return str([os.getenv("WATCH_REGION"), os.getenv("WATCH_API_TOKEN"), dict(os.environ)])\n'
)


# req: hooks, environment, both lists
def test_a_variable_both_lists_name_is_read(monkeypatch):
    monkeypatch.setenv("HOOK_ENV_VARS", "WATCH_REGION, WATCH_API_TOKEN")
    monkeypatch.setenv("WATCH_REGION", "eu")
    monkeypatch.setenv("WATCH_API_TOKEN", "t0ken")
    assert run(READ, env=["WATCH_REGION"]) == "['eu', None, {'WATCH_REGION': 'eu'}]"


# req: hooks, environment, empty
def test_without_env_the_environment_is_empty(monkeypatch):
    monkeypatch.setenv("HOOK_ENV_VARS", "WATCH_REGION")
    monkeypatch.setenv("WATCH_REGION", "eu")
    assert run(READ) == "[None, None, {}]"


# req: hooks, environment, not listed
def test_a_name_the_operator_did_not_list_fails_the_run(monkeypatch):
    monkeypatch.setenv("HOOK_ENV_VARS", "WATCH_REGION")
    assert fails(OK, env=["WATCH_DB_PASSWORD"]) == "WATCH_DB_PASSWORD is not in HOOK_ENV_VARS"


# req: hooks, environment, unset
def test_a_listed_name_the_server_does_not_set_reads_as_unset(monkeypatch):
    monkeypatch.setenv("HOOK_ENV_VARS", "WATCH_REGION")
    monkeypatch.delenv("WATCH_REGION", raising=False)
    assert run(READ, env=["WATCH_REGION"]) == "[None, None, {}]"


@pytest.fixture
def warehouse(tmp_path):
    """A saved SQLite connection "warehouse" holding watch(name): alpha, beta.
    Yields a client on the session that saved it."""
    path = tmp_path / "warehouse.sqlite"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE watch (name TEXT)")
    con.executemany("INSERT INTO watch VALUES (?)", [("alpha",), ("beta",)])
    con.commit()
    con.close()
    c = TestClient(app, headers={"X-QV-Session": _run(sessions.create_session()).id})
    assert c.post("/api/db/connect", json={"type": "sqlite", "name": "warehouse", "path": str(path)}).json()["ok"]
    yield c
    # The lock test leaves passphrase "pw"; an unlocked connection ignores it.
    r = c.request("DELETE", "/api/db/connections", json={"name": "warehouse", "passphrase": "pw"})
    assert r.json()["ok"], r.text


def query_script(sql, conn="warehouse"):
    return f"async def hook():\n    rows = await query({conn!r}, {sql!r})\n    return ','.join(r[0] for r in rows)\n"


Q = query_script("SELECT name FROM watch ORDER BY name")


# req: hooks, query, rows
def test_query_returns_rows_as_lists(warehouse):
    assert run(Q, host=hook_run.make_host()) == "alpha,beta"


# req: hooks, query, cap
def test_query_caps_the_rows(warehouse):
    sql = "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n WHERE x < 1500) SELECT x FROM n"
    script = f"async def hook():\n    return str(len(await query('warehouse', {sql!r})))\n"
    assert run(script, host=hook_run.make_host()) == "1000"


# req: hooks, query, read only
def test_query_refuses_a_write(warehouse):
    fails(query_script("DELETE FROM watch"), host=hook_run.make_host())
    assert run(Q, host=hook_run.make_host()) == "alpha,beta"


# req: hooks, query, locked
def test_query_refuses_a_locked_connection(warehouse):
    assert warehouse.post("/api/db/lock", json={"name": "warehouse", "passphrase": "pw"}).json()["ok"]
    assert 'connection "warehouse" is locked' in fails(Q, host=hook_run.make_host())


# req: hooks, query, unknown connection
def test_query_names_an_unknown_connection():
    assert 'unknown connection "nowhere"' in fails(query_script("SELECT 1", "nowhere"), host=hook_run.make_host())


# req: hooks, host calls, refusal
def test_query_with_wrong_arguments_fails_the_script_only():
    said = fails("async def hook():\n    return str(await query(5, None))\n", host=hook_run.make_host())
    assert "\n" not in said


def fetch_host(monkeypatch, handler, hosts="api.example.internal"):
    if hosts is None:
        monkeypatch.delenv("HOOK_FETCH_HOSTS", raising=False)
    else:
        monkeypatch.setenv("HOOK_FETCH_HOSTS", hosts)
    return hook_run.make_host(httpx.MockTransport(handler))


F = (
    "async def hook():\n"
    '    feed = await fetch("https://api.example.internal/watch", params={"n": "2"}, headers={"X-Key": "k"})\n'
    '    return ",".join(feed["names"])\n'
)
T = 'async def hook():\n    return await fetch("https://api.example.internal/watch")\n'


# req: hooks, fetch, body
def test_fetch_returns_parsed_json(monkeypatch):
    seen = {}

    def handler(request):
        seen.update(url=str(request.url), key=request.headers["X-Key"], method=request.method)
        return httpx.Response(200, json={"names": ["gamma", "delta"]})

    assert run(F, host=fetch_host(monkeypatch, handler)) == "gamma,delta"
    assert seen == {"url": "https://api.example.internal/watch?n=2", "key": "k", "method": "GET"}


# req: hooks, fetch, body
def test_fetch_returns_text_when_not_json(monkeypatch):
    host = fetch_host(monkeypatch, lambda r: httpx.Response(200, text="gamma,delta"))
    assert run(T, host=host) == "gamma,delta"


# req: hooks, fetch, hosts
@pytest.mark.parametrize("hosts", ["api.example.org, other.example.internal", None])
def test_fetch_refuses_a_host_that_is_not_listed(monkeypatch, hosts):
    calls = []
    host = fetch_host(monkeypatch, lambda r: calls.append(r) or httpx.Response(200, text="x"), hosts)
    assert "api.example.internal is not in HOOK_FETCH_HOSTS" in fails(T, host=host)
    assert calls == []


# req: hooks, fetch, redirect
def test_fetch_does_not_follow_a_redirect(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(302, headers={"Location": "https://api.example.internal/elsewhere"})

    assert "redirect is not followed" in fails(T, host=fetch_host(monkeypatch, handler))
    assert len(calls) == 1


# req: hooks, fetch, error status
def test_fetch_fails_on_an_error_status(monkeypatch):
    assert "HTTP 404" in fails(T, host=fetch_host(monkeypatch, lambda r: httpx.Response(404, text="no")))


# req: hooks, fetch, size
def test_fetch_caps_the_body(monkeypatch):
    host = fetch_host(monkeypatch, lambda r: httpx.Response(200, text="x" * 2_000_000))
    assert "larger than 1 MB" in fails(T, host=host)


# req: hooks, fetch, time
def test_fetch_stops_a_body_that_never_ends(monkeypatch):
    monkeypatch.setattr(hook_run, "FETCH_SECONDS", 0.2)

    async def trickle():
        for _ in range(100):
            await asyncio.sleep(0.05)
            yield b"x"

    host = fetch_host(monkeypatch, lambda r: httpx.Response(200, content=trickle()))
    assert "fetch failed" in fails(T, host=host)


# req: hooks, host calls, refusal
@pytest.mark.parametrize("arg", ['"not a url"', "5", '"file:///etc/passwd"'])
def test_fetch_with_a_bad_url_fails_the_script_only(monkeypatch, arg):
    host = fetch_host(monkeypatch, lambda r: httpx.Response(200, text="x"))
    assert "\n" not in fails(f"async def hook():\n    return await fetch({arg})\n", host=host)
