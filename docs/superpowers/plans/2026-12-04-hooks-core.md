# Hooks Core Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A user writes a hook on a new `/hooks` page, tries it, saves it, and QueryView runs it on a schedule in a sandbox and stores what it returns as the workspace parameter of the same name.

**Architecture:** Three new backend modules: `hook_run.py` runs one script in a Monty worker process with limits, an environment of its own and two host functions; `hooks.py` stores hooks; `hook_schedule.py` runs due hooks every 5 seconds and remembers how each ended. `app.py` exposes them under `/api/hooks`, and a new `HooksView.tsx` is the page.

**Tech Stack:** Python 3.11, FastAPI, SQLModel, Alembic, `pydantic-monty==1.7.0`, httpx, pytest; React 19, TypeScript, vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-04-hooks-design.md`. Read it first; this plan argues from it. This is plan 1 of 3: it leaves out the agent tools (plan 2) and git sync and YAML export (plan 3), so a saved hook is not committed or exported yet.

## Global Constraints

- The script is `async def hook() -> str`; a run feeds the script followed by `await hook()`.
- Limits per run: 10 s script CPU, 64 MB memory, 100 host calls, 60 s in total.
- A hook: `name` of letters, digits and `_`; `script` non-empty, at most 20,000 characters; `every` whole seconds, at least 60; `env` a list of names.
- A script reads a server variable only when `HOOK_ENV_VARS` and the hook's `env` both name it. A name in `env` that `HOOK_ENV_VARS` lacks fails the run: `<NAME> is not in HOOK_ENV_VARS`.
- `fetch` reaches only hosts in `HOOK_FETCH_HOSTS`; unset, every `fetch` is refused. GET only, no redirects, 1 MB, 10 s.
- `query` runs one read-only statement on a saved connection, at most 1,000 rows; a locked connection is refused.
- The value must be a string of at most `MAX_TEXT_PARAM` characters that is `sendable`. Run now stores nothing; only a scheduled run of a saved hook stores.
- A failed run stores nothing and keeps the last value.
- Repo rules: `uv run`, imports at file top, no `__all__`, invented example names only, no AI attribution in commits. Load the project `vmodel` skill before adding a test and before editing docs: each task writes its doc statement and `<!-- req: slug -->` first, then the failing test naming the ID.
- `uv run python scripts/vmodel_check.py --strict` exits 0 at the end of every task.

## Review Focus

1. **One hook's failure must not stop the others or the loop:** a script error, a store error or a workspace deleted mid-tick. Test in Task 4.
2. **A script that returns nothing, or defines a plain `def hook()`:** the user gets one clear line, not a traceback. Tests in Task 1.
3. **A hook renamed or deleted while it has a last run:** its status is dropped and it never runs again under the old name. Test in Task 4.
4. **A script passing wrong arguments to a host function** (`query(5, None)`, `fetch("not a url")`): the script gets an error; the server does not raise. Tests in Task 3.
5. **`every` and `env` typed on the page** (`" 600 "`, `"A, B,,A"`): the page sends an integer and a clean list, and the API refuses anything else with a message. Tests in Tasks 5 and 6.

## File Structure

| File | Responsibility |
|---|---|
| `backend/queryview/hook_run.py` (new) | Run one script: limits, environment lists, host functions, value check. |
| `backend/queryview/hooks.py` (new) | The `hooks` table and its CRUD; field rules. |
| `backend/queryview/hook_schedule.py` (new) | The tick, the loop, the last run of each hook. |
| `backend/queryview/migrations/versions/b2d4f6a8c0e1_hooks.py` (new) | Create `hooks`. |
| `backend/queryview/connect.py` | `saved_target`: a saved connection without a session. |
| `backend/queryview/dashboard_queries.py` | `value_error`, shared with the PUT route. |
| `backend/queryview/workspaces.py` | Hooks count as entities. |
| `backend/queryview/app.py` | `/api/hooks` routes, the loop in `lifespan`, `hook_error` on a run's params. |
| `frontend/src/app/hooks.ts` (new) | Client for `/api/hooks` and the page's pure helpers. |
| `frontend/src/app/HooksView.tsx` (new) | The page. |
| `frontend/src/app/App.tsx` | Nav link, route, page title. |
| `frontend/src/core/dashboard/params.ts`, `frontend/src/core/widgets/ParamSelect.tsx` | `hook_error` under a parameter. |
| `docs/designs/hooks.md`, `docs/user_guide/hooks.md` (new) | The design and the guide page. |

---

### Task 1: Run a script in the sandbox

**Files:**
- Create: `backend/queryview/hook_run.py`, `backend/queryview/test_hook_run.py`, `docs/designs/hooks.md`
- Modify: `pyproject.toml`, `uv.lock`, `backend/queryview/dashboard_queries.py`, `backend/queryview/app.py:883-898`, `CONTRIBUTING.md`

**Interfaces:**
- Produces:
  - `dashboard_queries.value_error(value: object) -> str | None`: `None`, or `f"value must be a string of at most {MAX_TEXT_PARAM} characters"`.
  - `hook_run.HookError(Exception)`: a run that produced no value; `str(e)` is one line for the user.
  - `hook_run.Host = Mapping[str, Callable[..., Awaitable[Any]]]`.
  - `hook_run.allowed_env(names: list[str]) -> dict[str, str]`.
  - `async hook_run.run_script(script: str, env: list[str], host: Host) -> str`.
  - Module constants `CPU_SECONDS = 10`, `MEMORY_BYTES = 64 * 1024 * 1024`, `HOST_CALLS = 100`, `RUN_SECONDS = 60`.

- [ ] **Step 1: Add the dependency**

`pydantic-monty==1.7.0` in `[project] dependencies`, then `uv lock`.

- [ ] **Step 2: Write the statements**

`docs/designs/hooks.md`, shaped like `docs/designs/scripts.md`, with these IDs and the spec's text for each: `sandbox-walls` (no server file, socket, process), `limits` (the four limits), `env-lists` (the two lists), `value` (the return value's rule). Add the page to `CONTRIBUTING.md`'s docs list.

- [ ] **Step 3: Write the failing tests**

```python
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
@pytest.mark.parametrize("body, said", [
    ("    return 5", "hook() must return a string"),
    ("    pass", "hook() must return a string"),
    (f'    return "x" * {MAX_TEXT_PARAM + 1}', f"at most {MAX_TEXT_PARAM} characters"),
])
def test_a_value_that_is_not_a_short_string_fails(body, said):
    assert said in fails("async def hook():\n" + body + "\n")

# req: designs/hooks/value
def test_a_script_without_an_async_hook_fails_in_one_line():
    for script in ("x = 1\n", 'def hook():\n    return "a"\n', "async def hook(:\n"):
        assert "\n" not in fails(script)

# req: designs/hooks/sandbox-walls
@pytest.mark.parametrize("body", [
    'open("/etc/passwd").read()',
    'open("/proc/self/environ").read()',
    '__import__("socket")',
])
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
    assert "MemoryError" in fails('async def hook():\n    xs = []\n    while True:\n        xs.append("x" * 1_000_000)\n')

# req: designs/hooks/limits
def test_host_calls_are_capped(monkeypatch):
    monkeypatch.setattr(hook_run, "HOST_CALLS", 3)
    async def one(): return 1
    said = fails("async def hook():\n    for _ in range(9):\n        await one()\n    return ''\n", host={"one": one})
    assert "suspension limit" in said

# req: designs/hooks/limits
def test_a_run_that_waits_too_long_is_stopped(monkeypatch):
    monkeypatch.setattr(hook_run, "RUN_SECONDS", 1)
    async def slow(): await asyncio.sleep(30)
    assert "1 s" in fails("async def hook():\n    await slow()\n    return ''\n", host={"slow": slow})

READ = 'import os\nasync def hook():\n    return str([os.getenv("WATCH_REGION"), os.getenv("WATCH_API_TOKEN"), dict(os.environ)])\n'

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
```

- [ ] **Step 4: Run them and see them fail**

Run: `uv run --group test pytest backend/queryview/test_hook_run.py -q`
Expected: every test fails on `hook_run` not existing.

- [ ] **Step 5: Implement `value_error`, and use it in the PUT route**

`workspaces_put_value` keeps its message and status; only the check moves.

- [ ] **Step 6: Implement `hook_run.py`**

`allowed_env` splits `HOOK_ENV_VARS` on commas, strips each name, and raises `HookError(f"{name} is not in HOOK_ENV_VARS")` for the first `env` name it lacks. `run_script`:

```python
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
```

`_last_line` is the last non-empty line of `str(e)`. The module docstring states the walls and links `docs/designs/hooks.md`.

- [ ] **Step 7: Run the tests and the PUT route's**

Run: `uv run --group test pytest backend/queryview/test_hook_run.py backend/queryview/test_workspaces.py backend/queryview/test_api_db.py -q`
Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add pyproject.toml uv.lock backend/queryview docs/designs/hooks.md CONTRIBUTING.md
git commit -m "Hooks: run a script in a sandbox"
```

---

### Task 2: Store hooks

**Files:**
- Create: `backend/queryview/hooks.py`, `backend/queryview/test_hooks.py`, `backend/queryview/migrations/versions/b2d4f6a8c0e1_hooks.py`
- Modify: `backend/queryview/workspaces.py:83-84,192-196`, `backend/queryview/conftest.py` (`wipe_workspace_entities` also deletes hooks), `docs/architecture/storage.md`

**Interfaces:**
- Produces:
  - `hooks.MIN_EVERY = 60`, `hooks.MAX_SCRIPT = 20_000`.
  - `hooks.hook_fields_error(name: object, script: object, every: object, env: object) -> str | None`.
  - `async hooks.upsert_hook(name: str, script: str, every: int, env: list[str], *, workspace_id: int) -> None`.
  - `async hooks.get_hook(name: str, workspace_id: int) -> dict[str, Any] | None`: `{name, script, every, env, updated_at}`.
  - `async hooks.list_hooks(workspace_id: int) -> list[dict[str, Any]]`: `{name, every, updated_at}`, by name.
  - `async hooks.all_hooks() -> list[dict[str, Any]]`: `get_hook`'s shape plus `workspace_id` and `workspace` (its name), every workspace.
  - `async hooks.rename_hook(old: str, new: str, *, workspace_id: int) -> None`: `KeyError` when `old` is missing, `ValueError` when `new` is taken.
  - `async hooks.delete_hook(name: str, *, workspace_id: int) -> None`: `KeyError` when missing.

- [ ] **Step 1: Write the statement**

`docs/architecture/storage.md`, a "Hooks" section with `<!-- req: hooks -->`: the columns (`workspace_id`, `name`, `script`, `every`, `env` as JSON text, `updated_at`), unique per workspace and name, following a renamed workspace, and keeping a workspace from being deleted.

- [ ] **Step 2: Write the failing tests**

```python
# req: architecture/storage/hooks
def test_a_hook_round_trips(default_ws_id):
    _run(hooks.upsert_hook("watchlist", OK, 600, ["WATCH_REGION"], workspace_id=default_ws_id))
    h = _run(hooks.get_hook("watchlist", default_ws_id))
    assert (h["script"], h["every"], h["env"]) == (OK, 600, ["WATCH_REGION"])
    assert [x["name"] for x in _run(hooks.list_hooks(default_ws_id))] == ["watchlist"]

# req: architecture/storage/hooks
def test_all_hooks_names_each_workspace(default_ws_id): ...   # two workspaces, one hook each; `workspace` is the name

# req: architecture/storage/hooks
def test_rename_and_delete(default_ws_id): ...                # KeyError on a missing name, ValueError on a taken one

# req: architecture/storage/hooks
def test_a_workspace_that_owns_a_hook_is_not_deleted(): ...   # WorkspaceError, status 409

@pytest.mark.parametrize("fields, said", [
    (("watch list", OK, 600, []), "hook name is letters, digits and _"),
    (("watchlist", "  ", 600, []), "script is required"),
    (("watchlist", "x" * 20_001, 600, []), "script is longer than 20,000 characters"),
    (("watchlist", OK, 59, []), "every must be a whole number of seconds, at least 60"),
    (("watchlist", OK, "600", []), "every must be a whole number of seconds, at least 60"),
    (("watchlist", OK, True, []), "every must be a whole number of seconds, at least 60"),
    (("watchlist", OK, 600, ["A", 5]), "env must be a list of variable names"),
    (("watchlist", OK, 600, "A"), "env must be a list of variable names"),
])
def test_field_rules(fields, said):
    assert hooks.hook_fields_error(*fields) == said

def test_good_fields_pass():
    assert hooks.hook_fields_error("watchlist", OK, 60, ["WATCH_REGION"]) is None
```

The field tests are unit tests of `hooks.py` and carry no ID. Each test wipes the workspace's hooks first with `wipe_workspace_entities`.

- [ ] **Step 3: Run them and see them fail**

Run: `uv run --group test pytest backend/queryview/test_hooks.py -q`
Expected: FAIL on `hooks` not existing.

- [ ] **Step 4: Implement**

`hooks.py` mirrors `dashboards.py`: a `Hook` SQLModel on `hooks` with `UniqueConstraint("workspace_id", "name", name="uq_hooks_ws_name")`. The name rule reuses `_IDENT` from `dashboard_params.py`. The migration revises `a1c3e5f7b9d0`. In `workspaces.py`, add a `hooks` table clause beside `_dashboards_table` and count both in `_entity_count`; `delete_workspace`'s still-empty guard checks both.

- [ ] **Step 5: Run the tests**

Run: `uv run --group test pytest backend/queryview/test_hooks.py backend/queryview/test_workspaces.py backend/queryview/test_migrations.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add backend/queryview docs/architecture/storage.md
git commit -m "Hooks: the hooks table and its store"
```

---

### Task 3: What a script can call

**Files:**
- Modify: `backend/queryview/hook_run.py`, `backend/queryview/connect.py` (after `connection_target`), `backend/queryview/test_hook_run.py`, `docs/designs/hooks.md`
- Test: `backend/queryview/test_hook_run.py`, `backend/queryview/test_locked_connections.py`

**Interfaces:**
- Consumes: `run_script`, `Host` (Task 1).
- Produces:
  - `async connect.saved_target(name: str, database: str | None) -> tuple[str, DriverConfig, str | None] | tuple[str, str]`: `connection_target`'s reply for a saved connection and no session. `("unknown", 'unknown connection "x"')`, `("locked", 'connection "x" is locked')` whenever the connection has a lock, `("failed", 'no database selected on "x"')`.
  - `hook_run.make_host(transport: httpx.AsyncBaseTransport | None = None) -> Host`: `{"query": ..., "fetch": ...}`. `transport` is for tests.
  - Constants `QUERY_ROWS = 1000`, `FETCH_BYTES = 1_000_000`, `FETCH_SECONDS = 10`.

- [ ] **Step 1: Write the statements**

In `docs/designs/hooks.md`: `host-query` and `host-fetch`, with the spec's "What a script can call" text.

- [ ] **Step 2: Write the failing tests**

Tests save a SQLite connection on a temp file holding `watch(name)` with rows `alpha`, `beta`; copy the save-a-connection calls from `test_connect_flow.py`. `fetch` tests pass `httpx.MockTransport` to `make_host`.

```python
Q = 'async def hook():\n    rows = await query("warehouse", "SELECT name FROM watch ORDER BY name")\n    return ",".join(r[0] for r in rows)\n'

# req: designs/hooks/host-query
def test_query_returns_rows_as_lists(warehouse):
    assert run(Q, host=hook_run.make_host()) == "alpha,beta"

# req: designs/hooks/host-query
def test_query_refuses_a_write(warehouse): ...               # "DELETE FROM watch": HookError, and the rows are still there
# req: designs/hooks/host-query
def test_query_refuses_a_locked_connection(warehouse): ...   # lock it; 'connection "warehouse" is locked' in the message
# req: designs/hooks/host-query
def test_query_names_an_unknown_connection(): ...            # 'unknown connection "nowhere"'
# req: designs/hooks/host-query
def test_query_with_wrong_arguments_fails_the_script_only(): ...  # query(5, None): HookError, one line

F = 'async def hook():\n    feed = await fetch("https://api.example.internal/watch", params={"n": "2"}, headers={"X-Key": "k"})\n    return ",".join(feed["names"])\n'

# req: designs/hooks/host-fetch
def test_fetch_returns_parsed_json(monkeypatch):
    monkeypatch.setenv("HOOK_FETCH_HOSTS", "api.example.internal")
    seen = {}
    def handler(request):
        seen.update(url=str(request.url), key=request.headers["X-Key"], method=request.method)
        return httpx.Response(200, json={"names": ["gamma", "delta"]})
    assert run(F, host=hook_run.make_host(httpx.MockTransport(handler))) == "gamma,delta"
    assert seen == {"url": "https://api.example.internal/watch?n=2", "key": "k", "method": "GET"}

# req: designs/hooks/host-fetch
def test_fetch_returns_text_when_not_json(monkeypatch): ...  # content-type text/plain: the body's text
# req: designs/hooks/host-fetch
def test_fetch_refuses_an_unlisted_host(monkeypatch): ...    # "api.example.internal is not in HOOK_FETCH_HOSTS"; the handler is never called
# req: designs/hooks/host-fetch
def test_fetch_is_refused_when_no_host_is_listed(monkeypatch): ...  # HOOK_FETCH_HOSTS unset
# req: designs/hooks/host-fetch
def test_fetch_does_not_follow_a_redirect(monkeypatch): ...  # 302: HookError, one request seen
# req: designs/hooks/host-fetch
def test_fetch_caps_the_body(monkeypatch): ...               # a 2 MB body: "larger than 1 MB"
# req: designs/hooks/host-fetch
def test_fetch_with_a_bad_url_fails_the_script_only(monkeypatch): ...  # fetch("not a url"), fetch(5): HookError, one line
```

Add to `test_locked_connections.py`: `saved_target` on a locked saved connection returns `("locked", ...)` even for a tab that unlocked it.

- [ ] **Step 3: Run them and see them fail**

Run: `uv run --group test pytest backend/queryview/test_hook_run.py -q`
Expected: the new tests FAIL on `make_host` not existing.

- [ ] **Step 4: Implement `saved_target` and `make_host`**

Both host functions raise `RuntimeError(message)` for a refusal; Monty turns it into the script's exception and `run_script` into a `HookError`. `query` checks its argument types itself, calls `saved_target`, then `DRIVERS[type].run_sql(config, sql.rstrip().rstrip(";"), database, QUERY_ROWS)` and returns `rows.data`. `fetch` accepts `http` and `https`, compares `urlsplit(url).hostname` with the comma-separated `HOOK_FETCH_HOSTS`, uses one `httpx.AsyncClient(transport=transport, follow_redirects=False, timeout=FETCH_SECONDS)` per call, streams the body up to `FETCH_BYTES`, raises on a 3xx (`redirect is not followed`) and on any other non-2xx (`HTTP 404`), and returns `json.loads` of the body when the content type names JSON, else the text.

- [ ] **Step 5: Run the tests**

Run: `uv run --group test pytest backend/queryview/test_hook_run.py backend/queryview/test_locked_connections.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add backend/queryview docs/designs/hooks.md
git commit -m "Hooks: query and fetch for scripts"
```

---

### Task 4: The schedule

**Files:**
- Create: `backend/queryview/hook_schedule.py`, `backend/queryview/test_hook_schedule.py`
- Modify: `backend/queryview/app.py:87-98` (`lifespan`), `docs/designs/hooks.md`

**Interfaces:**
- Consumes: `hooks.all_hooks` (Task 2), `hook_run.run_script`, `hook_run.make_host`, `HookError` (Tasks 1, 3), `workspaces.store_value`.
- Produces:
  - `hook_schedule.TICK_SECONDS = 5`.
  - `async hook_schedule.tick(now: float | None = None) -> None`: run every due hook, one after another. `now` is seconds, `time.time()` when `None`.
  - `hook_schedule.status(workspace_id: int, name: str) -> dict[str, Any] | None`: `{"at": <unix ms>, "value": str}` or `{"at": <unix ms>, "error": str}`.
  - `hook_schedule.errors(workspace: str) -> dict[str, str]`: hook name to message, for hooks of that workspace whose last run failed.
  - `hook_schedule.forget() -> None`: clear the in-memory state (tests).
  - `async hook_schedule.run_forever() -> None`.

- [ ] **Step 1: Write the statement**

In `docs/designs/hooks.md`: `schedule`, with the spec's "The scheduler" text.

- [ ] **Step 2: Write the failing tests**

Each test calls `hook_schedule.forget()` and wipes the workspace's hooks first. `_save(name, script, every=60)` upserts into the default workspace; `_value(name)` reads `session_values` through a session on it, as `test_workspaces.py` does.

```python
# req: designs/hooks/schedule
def test_a_saved_hook_runs_on_the_next_tick_and_stores_its_value(default_ws_id):
    _save("watchlist", OK)
    _run(hook_schedule.tick(now=1000))
    assert _value("watchlist") == "alpha,beta"
    assert hook_schedule.status(default_ws_id, "watchlist")["value"] == "alpha,beta"

# req: designs/hooks/schedule
def test_it_runs_again_only_after_every_seconds(default_ws_id, monkeypatch): ...
    # count run_script calls: tick(1000) runs, tick(1030) does not, tick(1060) does

# req: designs/hooks/schedule
def test_a_resaved_hook_runs_on_the_next_tick(default_ws_id): ...   # tick(1000), save a new script, tick(1005) stores the new value

# req: designs/hooks/schedule
def test_a_failed_run_keeps_the_last_value_and_says_why(default_ws_id):
    _save("watchlist", OK); _run(hook_schedule.tick(now=1000))
    _save("watchlist", 'async def hook():\n    raise ValueError("bad feed")\n'); _run(hook_schedule.tick(now=1005))
    assert _value("watchlist") == "alpha,beta"
    assert hook_schedule.status(default_ws_id, "watchlist")["error"] == "ValueError: bad feed"
    assert hook_schedule.errors("default") == {"watchlist": "ValueError: bad feed"}

# req: designs/hooks/schedule
def test_the_next_good_run_clears_the_error(default_ws_id): ...

# req: designs/hooks/schedule
def test_one_broken_hook_does_not_stop_the_others(default_ws_id, monkeypatch): ...
    # hooks "a" (run_script raises RuntimeError, not HookError) and "b": tick returns, "b" stored, "a" has an error

# req: designs/hooks/schedule
def test_a_deleted_or_renamed_hook_is_forgotten(default_ws_id): ...
    # tick, delete: status is None after the next tick; rename: old name None, new name runs

# req: designs/hooks/schedule
def test_a_hook_of_a_workspace_deleted_mid_tick_stores_nothing(monkeypatch): ...
    # all_hooks returns a hook whose workspace no longer exists: tick returns, no row written
```

- [ ] **Step 3: Run them and see them fail**

Run: `uv run --group test pytest backend/queryview/test_hook_schedule.py -q`
Expected: FAIL on `hook_schedule` not existing.

- [ ] **Step 4: Implement**

State is one module dict keyed by `(workspace_id, name)`, each entry holding the hook's `updated_at` when it last ran, the run's time, the workspace's name, and the value or error. A hook is due when it has no entry, its `updated_at` differs, or `now - at >= every`. `tick` drops entries whose key is no longer in `all_hooks()`. Around each hook: `except Exception as e`, recording `str(e)` as its error, so nothing escapes `tick`. `run_forever` loops `tick()` then `asyncio.sleep(TICK_SECONDS)`, logging and continuing on any exception, as `_poll` in `server/main.py` does. `lifespan` starts it with `asyncio.create_task` and cancels it on exit, the same way.

- [ ] **Step 5: Run the tests**

Run: `uv run --group test pytest backend/queryview/test_hook_schedule.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add backend/queryview docs/designs/hooks.md
git commit -m "Hooks: run saved hooks on a schedule"
```

---

### Task 5: The API

**Files:**
- Create: `backend/queryview/test_api_hooks.py`
- Modify: `backend/queryview/app.py` (new routes after the dashboards block at 636-703; `/api/runqueries` at 602-632), `docs/architecture/api.md`

**Interfaces:**
- Consumes: Tasks 1 to 4.
- Produces (all take the workspace as dashboards do: `workspace` in the query string for GET and DELETE, in the body otherwise; missing means the fallback):
  - `GET /api/hooks` → `{hooks: [{name, every, updated_at, last_run?}]}`.
  - `GET /api/hooks/{name}` → `{name, script, every, env, updated_at, last_run?}`; 404 `{error: "not found"}`.
  - `POST /api/hooks` `{name, script, every, env?, workspace?}` → `{ok: true}`; 400 `{ok: false, message}` with `hook_fields_error`'s text.
  - `POST /api/hooks/{name}/rename` `{new_name, workspace?}` → `{ok: true}`; 400 bad name, 404 unknown, 409 taken.
  - `DELETE /api/hooks/{name}` → `{ok: true}`; 404 unknown.
  - `POST /api/hooks/run` `{script, env?}` → 200 `{ok: true, value}` or 200 `{ok: false, message}`; 400 when `script` is not a non-empty string or `env` is not a list of strings.
  - `last_run` is `hook_schedule.status`'s dict, absent when the hook has not run.
  - A `/api/runqueries` reply's resolved `workspace.<name>` entry gains `hook_error: <message>` when `hook_schedule.errors` has `<name>` for the session's workspace.

- [ ] **Step 1: Write the statements**

In `docs/architecture/api.md`: a "Hooks" section with `<!-- req: hooks-api -->` listing the routes above, and `<!-- req: hook-error -->` beside the run reply's `params`.

- [ ] **Step 2: Write the failing tests**

```python
# req: architecture/api/hooks-api
def test_save_get_list_rename_delete():
    c = TestClient(app)
    assert c.post("/api/hooks", json={"name": "watchlist", "script": OK, "every": 600, "env": ["A"]}).json() == {"ok": True}
    assert c.get("/api/hooks/watchlist").json()["env"] == ["A"]
    assert [h["name"] for h in c.get("/api/hooks").json()["hooks"]] == ["watchlist"]
    assert c.post("/api/hooks/watchlist/rename", json={"new_name": "watch2"}).status_code == 200
    assert c.get("/api/hooks/watchlist").status_code == 404
    assert c.delete("/api/hooks/watch2").json() == {"ok": True}
    assert c.delete("/api/hooks/watch2").status_code == 404

# req: architecture/api/hooks-api
@pytest.mark.parametrize("body, said", [
    ({"name": "watchlist", "script": OK, "every": "600"}, "every must be a whole number of seconds, at least 60"),
    ({"name": "watch list", "script": OK, "every": 600}, "hook name is letters, digits and _"),
    ({"name": "watchlist", "script": OK, "every": 600, "env": "A"}, "env must be a list of variable names"),
])
def test_a_bad_hook_is_refused_with_the_reason(body, said): ...   # 400, message == said

# req: architecture/api/hooks-api
def test_rename_refusals(): ...        # 404 unknown, 409 onto a taken name, 400 onto "bad name"

# req: architecture/api/hooks-api
def test_run_returns_the_value_and_stores_nothing():
    c = TestClient(app)
    assert c.post("/api/hooks/run", json={"script": OK}).json() == {"ok": True, "value": "alpha,beta"}
    # no hook row, no workspace value

# req: architecture/api/hooks-api
def test_run_reports_a_failure_as_a_message(): ...   # 200, {"ok": False, "message": "ValueError: bad feed"}
# req: architecture/api/hooks-api
def test_run_refuses_a_malformed_body(): ...         # {"script": 5}, {"script": OK, "env": "A"}: 400

# req: architecture/api/hooks-api
def test_last_run_follows_the_schedule(): ...        # save, hook_schedule.tick(), GET carries last_run.value

# req: architecture/api/hook-error
def test_a_failed_hook_marks_its_workspace_parameter(): ...
    # save a failing hook, tick, POST /api/runqueries with params [{name: "workspace.watchlist", kind: "text", readonly: true}]
    # on a session: the resolved entry has hook_error; after a good run it has none
```

- [ ] **Step 3: Run them and see them fail**

Run: `uv run --group test pytest backend/queryview/test_api_hooks.py -q`
Expected: FAIL with 404 or 405 on `/api/hooks`.

- [ ] **Step 4: Implement the routes**

Register `POST /api/hooks/run` before `/api/hooks/{name}/rename`. `run` calls `run_script(script, env, make_host())` and maps `HookError` to `{ok: false, message}`. For `hook_error`, look the session's workspace up only when `hook_schedule` holds any error and the reply has a `workspace.` parameter.

- [ ] **Step 5: Run the backend suite**

Run: `uv run --group test pytest backend/queryview scripts -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add backend/queryview docs/architecture/api.md
git commit -m "Hooks: the /api/hooks routes and hook_error on a run"
```

---

### Task 6: The Hooks page

**Files:**
- Create: `frontend/src/app/hooks.ts`, `frontend/src/app/hooks.test.ts`, `frontend/src/app/HooksView.tsx`, `e2e/hooks.spec.ts`, `docs/user_guide/hooks.md`
- Modify: `frontend/src/app/App.tsx:650-760,818-823`, `frontend/src/core/dashboard/params.ts:11-18`, `frontend/src/core/widgets/ParamSelect.tsx`, `docs/user_guide/dashboard.md`, `docs/user_guide/queryview.md`, `docs/user_guide/docker.md`, `README.md`

**Interfaces:**
- Consumes: the Task 5 routes.
- Produces, in `hooks.ts`:
  - `type LastRun = { at: number; value?: string; error?: string }`.
  - `type Hook = { name: string; script: string; every: number; env: string[]; last_run?: LastRun }`.
  - `NEW_HOOK: Hook`: `{ name: '', script: 'async def hook():\n    return ""\n', every: 600, env: [] }`.
  - `parseEnv(text: string): string[]`: split on commas and whitespace, drop empties and repeats, keep order.
  - `parseEvery(text: string): number | null`: the whole number of at least 60 the trimmed text holds, else `null`.
  - `listHooks(workspace)`, `getHook(workspace, name)`, `saveHook(workspace, hook)`, `renameHook(workspace, name, newName)`, `deleteHook(workspace, name)`, `runHook(script, env)`, each returning the route's JSON.
- `ResolvedParam` gains `hook_error?: string`.
- Test IDs: `nav-hooks`, `hooks-view`, `hook-select`, `hook-save`, `hook-rename`, `hook-delete`, `hook-every`, `hook-env`, `hook-script`, `hook-run`, `hook-run-result`, `hook-last-run`, `param-hook-error`.

- [ ] **Step 1: Write the guide page**

`docs/user_guide/hooks.md`, shaped like `docs/user_guide/scripts.md`: the opening names `/hooks` and links dashboard.md's workspace parameters; the spec's page sketch; then these statements: `write-hook` (New hook, Run now, Save), `hook-value` (a saved hook's value reaches a dashboard that declares the parameter), `hook-failure` (a failing hook keeps the value and shows its error on the page and under the parameter), `rename-delete`; then the two functions, the environment lists and the limits, each linking `docs/designs/hooks.md`. Join it to `README.md`'s docs list. One line each in `dashboard.md` ("Pushing a workspace value" links here), `queryview.md` (`/hooks` in the page list) and `docker.md` (`HOOK_ENV_VARS`, `HOOK_FETCH_HOSTS`).

- [ ] **Step 2: Write the failing unit tests**

```ts
test('parseEnv keeps clean, unique names in order', () => {
  expect(parseEnv(' A, B,,A  C ')).toEqual(['A', 'B', 'C'])
  expect(parseEnv('')).toEqual([])
})
test('parseEvery takes a whole number of at least 60', () => {
  expect(parseEvery(' 600 ')).toBe(600)
  for (const bad of ['59', '6.5', 'ten', '', '-60']) expect(parseEvery(bad)).toBeNull()
})
```

- [ ] **Step 3: Write the failing browser tests**

`e2e/hooks.spec.ts`, using `e2e/fixtures.ts`; none needs a database. Hook names are `e2e_${uid(6)}` and each test deletes what it saved.

```ts
// req: user_guide/hooks/write-hook, user_guide/hooks/hook-value
test('a hook written on the page reaches a dashboard', ...)
// /hooks, New hook, type a script returning "alpha,beta", Run now shows "alpha,beta",
// Save (answer the name prompt), hook-last-run shows "alpha,beta"; a dashboard saved through the API with
// params [{name: `workspace.${name}`, kind: 'text', readonly: true}] and a <qv-param> shows "alpha,beta"

// req: user_guide/hooks/hook-failure
test('a failing hook says why and keeps the value', ...)
// re-save the script to raise ValueError("bad feed"): hook-last-run and param-hook-error show
// "ValueError: bad feed", and the parameter still reads "alpha,beta"

// req: user_guide/hooks/rename-delete
test('rename and delete', ...)
// Rename: the drop-down lists the new name only; Delete (confirm): it lists neither

// req: user_guide/hooks/write-hook
test('a bad interval is refused before saving', ...)
// type "30" in hook-every: Save is disabled
```

- [ ] **Step 4: Run them and see them fail**

Run: `npm test -w frontend -- hooks` and `npx playwright test e2e/hooks.spec.ts --trace off`
Expected: FAIL on the missing module and the missing `nav-hooks` link.

- [ ] **Step 5: Implement `hooks.ts` and `HooksView.tsx`**

Copy `ScriptsView.tsx` for the textarea, its size buttons and `useEditLock(panelRef, remoteId)`, and `DashboardView.tsx` for the toolbar: `window.prompt('Save hook as (name):')` on a draft's Save, refusing a name the list already holds; `window.prompt('Rename hook to:', name)`; `window.confirm` on Delete. Save is disabled while the page equals the stored hook (label **Saved**) or `parseEvery` is `null`. While a saved hook is shown, re-fetch it every 5 seconds for `last_run`. A draft is page state only: it is not kept in the session.

- [ ] **Step 6: Wire the page into `App.tsx`**

A `Link` to `/hooks` with `data-testid="nav-hooks"` after the Dashboards link; a route rendering `<HooksView key={`${sessionKey}:${workspace}`} remoteId={remoteId} />`, not behind `withDatabase`; `pageTitle` returns `'Hooks'`.

- [ ] **Step 7: Show `hook_error` under a parameter**

In `ParamSelect.tsx`, below a text parameter's input, render the message in a `data-testid="param-hook-error"` element when `param.hook_error` is set.

- [ ] **Step 8: Run every suite**

Run side by side: `npm test -w frontend`, `npm run lint -w frontend`, `uv run --group test pytest backend/queryview scripts -q`, `npx playwright test e2e/hooks.spec.ts e2e/acceptance.spec.ts e2e/dashboard.spec.ts --trace off`, `uv run python scripts/vmodel_check.py --strict`.
Expected: all PASS, the checker exits 0.

- [ ] **Step 9: Commit**

```bash
git add frontend e2e docs README.md
git commit -m "Hooks: the /hooks page"
```

---

## After this plan

- Plan 2: `push_hook`, `run_hook`, `list_hooks` and the draft push to the page.
- Plan 3: `hooks/{name}/` in git sync, `kind: hook` in YAML export, the viewer server skipping the folder.
- The spec and this plan are deleted in the change that ships plan 3.
