import asyncio

import pytest

from . import hook_run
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


# req: designs/hooks/value
def test_returns_the_scripts_value():
    assert run(OK) == "alpha,beta"


# req: designs/hooks/value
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


# req: designs/hooks/value
def test_a_script_without_an_async_hook_fails_in_one_line():
    for script in ("x = 1\n", 'def hook():\n    return "a"\n', "async def hook(:\n"):
        assert "\n" not in fails(script)


# req: designs/hooks/sandbox-walls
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


# req: designs/hooks/sandbox-walls
@pytest.mark.parametrize("module", ["socket", "subprocess", "ctypes"])
def test_io_modules_do_not_exist(module):
    assert "ModuleNotFoundError" in fails(f"import {module}\n" + OK)


# req: designs/hooks/limits
def test_an_endless_loop_is_stopped(monkeypatch):
    monkeypatch.setattr(hook_run, "CPU_SECONDS", 1)
    assert "TimeoutError" in fails("async def hook():\n    while True:\n        pass\n")


# req: designs/hooks/limits
def test_a_memory_bomb_is_stopped():
    bomb = 'async def hook():\n    xs = []\n    while True:\n        xs.append("x" * 1_000_000)\n'
    assert "MemoryError" in fails(bomb)


# req: designs/hooks/limits
def test_host_calls_are_capped(monkeypatch):
    monkeypatch.setattr(hook_run, "HOST_CALLS", 3)

    async def one():
        return 1

    script = "async def hook():\n    for _ in range(9):\n        await one()\n    return ''\n"
    assert "suspension limit" in fails(script, host={"one": one})


# req: designs/hooks/limits
def test_a_run_that_waits_too_long_is_stopped(monkeypatch):
    monkeypatch.setattr(hook_run, "RUN_SECONDS", 1)

    async def slow():
        await asyncio.sleep(30)

    assert "1 s" in fails("async def hook():\n    await slow()\n    return ''\n", host={"slow": slow})


READ = (
    "import os\nasync def hook():\n"
    '    return str([os.getenv("WATCH_REGION"), os.getenv("WATCH_API_TOKEN"), dict(os.environ)])\n'
)


# req: designs/hooks/env-lists
def test_a_variable_both_lists_name_is_read(monkeypatch):
    monkeypatch.setenv("HOOK_ENV_VARS", "WATCH_REGION, WATCH_API_TOKEN")
    monkeypatch.setenv("WATCH_REGION", "eu")
    monkeypatch.setenv("WATCH_API_TOKEN", "t0ken")
    assert run(READ, env=["WATCH_REGION"]) == "['eu', None, {'WATCH_REGION': 'eu'}]"


# req: designs/hooks/env-lists
def test_without_env_the_environment_is_empty(monkeypatch):
    monkeypatch.setenv("HOOK_ENV_VARS", "WATCH_REGION")
    monkeypatch.setenv("WATCH_REGION", "eu")
    assert run(READ) == "[None, None, {}]"


# req: designs/hooks/env-lists
def test_a_name_the_operator_did_not_list_fails_the_run(monkeypatch):
    monkeypatch.setenv("HOOK_ENV_VARS", "WATCH_REGION")
    assert fails(OK, env=["WATCH_DB_PASSWORD"]) == "WATCH_DB_PASSWORD is not in HOOK_ENV_VARS"


# req: designs/hooks/env-lists
def test_a_listed_name_the_server_does_not_set_reads_as_unset(monkeypatch):
    monkeypatch.setenv("HOOK_ENV_VARS", "WATCH_REGION")
    monkeypatch.delenv("WATCH_REGION", raising=False)
    assert run(READ, env=["WATCH_REGION"]) == "[None, None, {}]"
