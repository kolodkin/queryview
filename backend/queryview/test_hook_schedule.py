import asyncio

import pytest

from . import hook_run, hook_schedule, hooks, sessions, workspaces
from .workspaces import DEFAULT_WORKSPACE, session_values


def _run(coro):
    return asyncio.run(coro)


OK = 'async def hook():\n    return "alpha,beta"\n'
BAD = 'async def hook():\n    raise ValueError("bad feed")\n'


@pytest.fixture(autouse=True)
def _clean(default_ws_id, wipe_workspace_entities):
    hook_schedule.forget()
    wipe_workspace_entities(default_ws_id)
    yield
    hook_schedule.forget()
    wipe_workspace_entities(default_ws_id)


def _save(name, script, every=60, *, workspace_id):
    _run(hooks.upsert_hook(name, script, every, [], workspace_id=workspace_id))


def _value(name):
    _, values = _run(session_values(_run(sessions.create_session()).id))
    return values.get(name)


def _returns(text):
    return f"async def hook():\n    return {text!r}\n"


# req: hooks, schedule, tick
# req: hooks, schedule, due, first
# req: hooks, value, store
def test_a_saved_hook_runs_on_the_next_tick_and_stores_its_value(default_ws_id):
    _save("sched_first", OK, workspace_id=default_ws_id)
    _run(hook_schedule.tick(now=1000))
    assert _value("sched_first") == "alpha,beta"
    assert (hook_schedule.status(default_ws_id, "sched_first") or {}).get("value") == "alpha,beta"


# req: hooks, schedule, due, interval
def test_it_runs_again_only_after_every_seconds(default_ws_id, monkeypatch):
    calls = []

    async def counted(script, env, host):
        calls.append(script)
        return "x"

    monkeypatch.setattr(hook_run, "run_script", counted)
    _save("sched_every", OK, workspace_id=default_ws_id)
    _run(hook_schedule.tick(now=1000))
    _run(hook_schedule.tick(now=1030))
    assert len(calls) == 1
    _run(hook_schedule.tick(now=1060))
    assert len(calls) == 2


# req: hooks, schedule, due, saved
def test_a_resaved_hook_runs_on_the_next_tick(default_ws_id):
    _save("sched_resave", _returns("one"), workspace_id=default_ws_id)
    _run(hook_schedule.tick(now=1000))
    _save("sched_resave", _returns("two"), workspace_id=default_ws_id)
    _run(hook_schedule.tick(now=1005))
    assert _value("sched_resave") == "two"


# req: hooks, schedule, order
def test_due_hooks_run_one_after_another(default_ws_id, monkeypatch):
    events = []

    async def slow(script, env, host):
        events.append("start")
        await asyncio.sleep(0.01)
        events.append("end")
        return "x"

    monkeypatch.setattr(hook_run, "run_script", slow)
    _save("sched_one", OK, workspace_id=default_ws_id)
    _save("sched_two", OK, workspace_id=default_ws_id)
    _run(hook_schedule.tick(now=1000))
    assert events == ["start", "end", "start", "end"]


# req: hooks, failure, record
def test_a_failed_run_keeps_the_last_value_and_says_why(default_ws_id):
    _save("sched_fail", OK, workspace_id=default_ws_id)
    _run(hook_schedule.tick(now=1000))
    _save("sched_fail", BAD, workspace_id=default_ws_id)
    _run(hook_schedule.tick(now=1005))
    assert _value("sched_fail") == "alpha,beta"
    assert (hook_schedule.status(default_ws_id, "sched_fail") or {}).get("error") == "ValueError: bad feed"
    # The value on show is the one stored at the good run, 1000 s.
    assert hook_schedule.errors(DEFAULT_WORKSPACE) == {
        "sched_fail": {"error": "ValueError: bad feed", "value_at": 1_000_000}
    }


# req: hooks, failure, clear
def test_the_next_good_run_clears_the_error(default_ws_id):
    _save("sched_clear", BAD, workspace_id=default_ws_id)
    _run(hook_schedule.tick(now=1000))
    # No good run in this process: when the value was stored is unknown.
    assert hook_schedule.errors(DEFAULT_WORKSPACE) == {"sched_clear": {"error": "ValueError: bad feed"}}
    _save("sched_clear", _returns("fixed"), workspace_id=default_ws_id)
    _run(hook_schedule.tick(now=1005))
    assert hook_schedule.errors(DEFAULT_WORKSPACE) == {}
    assert _value("sched_clear") == "fixed"


# req: hooks, failure, isolation
def test_one_broken_hook_does_not_stop_the_others(default_ws_id, monkeypatch):
    real = hook_run.run_script

    async def flaky(script, env, host):
        if "boom" in script:
            raise RuntimeError("not a HookError")
        return await real(script, env, host)

    monkeypatch.setattr(hook_run, "run_script", flaky)
    _save("sched_a", "# boom\n" + OK, workspace_id=default_ws_id)
    _save("sched_b", _returns("bee"), workspace_id=default_ws_id)
    _run(hook_schedule.tick(now=1000))
    assert _value("sched_b") == "bee"
    assert (hook_schedule.status(default_ws_id, "sched_a") or {}).get("error") == "not a HookError"


# req: hooks, schedule, status
def test_a_deleted_or_renamed_hook_is_forgotten(default_ws_id):
    _save("sched_gone", OK, workspace_id=default_ws_id)
    _save("sched_old", _returns("renamed"), workspace_id=default_ws_id)
    _run(hook_schedule.tick(now=1000))
    _run(hooks.delete_hook("sched_gone", workspace_id=default_ws_id))
    _run(hooks.rename_hook("sched_old", "sched_new", workspace_id=default_ws_id))
    _run(hook_schedule.tick(now=1005))
    assert hook_schedule.status(default_ws_id, "sched_gone") is None
    assert hook_schedule.status(default_ws_id, "sched_old") is None
    assert (hook_schedule.status(default_ws_id, "sched_new") or {}).get("value") == "renamed"
    assert _value("sched_new") == "renamed"


# req: hooks, schedule, workspace deleted
def test_a_hook_of_a_workspace_deleted_mid_tick_stores_nothing(monkeypatch):
    async def ghost():
        return [
            {
                "workspace_id": 987654,
                "workspace": "sched-ghost",
                "name": "ghost",
                "script": OK,
                "every": 60,
                "env": [],
                "updated_at": 1,
            }
        ]

    monkeypatch.setattr(hooks, "all_hooks", ghost)
    _run(hook_schedule.tick(now=1000))
    assert _value("ghost") is None


# req: hooks, schedule, broken
def test_broken_hook_does_not_run_and_shows_error(default_ws_id, clone_base):
    d = clone_base / str(default_ws_id) / "hooks" / "stock"
    d.mkdir(parents=True)
    (d / "hook.py").write_text(_returns("1"))
    (d / "meta.yaml").write_text("every: [")
    _run(hook_schedule.tick(now=1000))
    got = hook_schedule.status(default_ws_id, "stock")
    assert got and "meta.yaml" in got["error"] and "value" not in got
    assert _value("stock") is None


# req: hooks, schedule, folder gone
def test_missing_local_path_does_not_stop_the_tick(default_ws_id, tmp_path):
    gone = tmp_path / "gone"
    gone.mkdir()
    _run(workspaces.create_workspace("hs-gone", local_path=str(gone)))
    try:
        gone.rmdir()
        _save("stock", _returns("7"), workspace_id=default_ws_id)
        _run(hook_schedule.tick(now=1000))
        assert _value("stock") == "7"
        assert _run(hooks.list_hooks(_run(workspaces.resolve("hs-gone")).id)) == []
    finally:
        _run(workspaces.delete_workspace("hs-gone"))
