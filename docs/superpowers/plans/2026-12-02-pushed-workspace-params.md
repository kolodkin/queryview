# Pushed Workspace Params Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An outside script sets a workspace parameter over REST, and a `readonly: true` workspace param shows that value in a box nobody can edit.

**Architecture:** A new `PUT /api/workspaces/{workspace}/values/{name}` calls the existing `workspaces.store_value`. `readonly` is parsed into `Param`, carried in each resolved param, enforced in `dashboard_queries._with_workspace_values` (a carried value is dropped), and drawn read-only by `<qv-param>`.

**Tech Stack:** FastAPI + SQLModel (backend), React/TS (frontend), pytest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-02-pushed-workspace-params-design.md`

## Global Constraints

- Load the project `vmodel` skill and `devpowers:vmodel` before each task: every doc statement gets an ID and a test naming it; `uv run python scripts/vmodel_check.py --strict` exits 0.
- `uv run`, never `python -m`. Imports at file top. No `__all__`.
- Example names invented (`sales_reporting`, `example.internal`); no tenant data.
- Values are capped at `MAX_TEXT_PARAM` (10_000). A param name after `workspace.` matches `[A-Za-z_][A-Za-z0-9_]*`.
- No commit trailer `Co-Authored-By: Claude` (root `AGENTS.md`).

## Review Focus

- `readonly: "yes"` (not a bool) → malformed declaration, not silently true. Test in Task 1.
- An app-page run carrying a value for a read-only param with `store=True` → neither used nor stored. Test in Task 1.
- PUT for a workspace renamed/deleted meanwhile → 404, nothing stored. Test in Task 2 (unknown name).
- PUT body not JSON / `value` missing or a number → 400, not 500. Test in Task 2.
- A read-only param on the viewer server (no store) → opens on its `default`, box read-only. Covered by Task 1's `resolve` test (flag carried) plus the doc line in Task 3.

---

### Task 1: `readonly` declaration and run

**Files:**
- Modify: `backend/queryview/dashboard_params.py` (`Param`, `_parse_entry`, `resolve`'s `settle`, module docstring)
- Modify: `backend/queryview/validation.py` (`_entry_error`)
- Modify: `backend/queryview/dashboard_queries.py` (`_with_workspace_values`)
- Modify: `docs/user_guide/dashboard.md` ("Workspace parameters"), `docs/designs/dashboards.md` ("Workspace parameters"), `backend/queryview/skills/queryview/SKILL.md:72-73`
- Test: `backend/queryview/test_dashboard_params.py`, `backend/queryview/test_validation.py`, `backend/queryview/test_dashboard_queries.py`

**Interfaces:**
- Produces: `Param.readonly: bool = False`; each resolved dict from `resolve()` gains `"readonly": bool` (always present).

- [ ] **Step 1: Docs.** In `dashboard.md` "Workspace parameters", add a bullet under `<!-- req: workspace-param-readonly -->`: a workspace param with `readonly: true` shows its value in a box nobody can edit; only [pushing a value](#pushing-a-value) sets it (anchor added in Task 2). In `designs/dashboards.md`, under a new `<!-- req: workspace-param-readonly-run -->`: a run ignores any value it carries for a read-only param, whoever sends it, so only the REST endpoint writes it. Add one line to `SKILL.md`: a `readonly: true` workspace param is set from outside; don't pass a value for it.

- [ ] **Step 2: Failing unit tests.**

```python
# test_dashboard_params.py (unit, no ID)
def test_readonly_is_a_workspace_params_flag():
    [p] = parse_params([{"name": "workspace.w", "kind": "text", "readonly": True}])
    assert p.readonly is True
    assert parse_params([{"name": "workspace.w", "kind": "text"}])[0].readonly is False
    assert parse_params([{"name": "note", "kind": "text", "readonly": True}]) == []
    assert parse_params([{"name": "workspace.w", "kind": "text", "readonly": "yes"}]) == []

def test_resolve_carries_readonly():  # use the file's existing resolve helper/runner
    # resolve([Param("workspace.w", "text", text="d", readonly=True)], {}, ...)[0]
    # == {"name": "workspace.w", "kind": "text", "options": [], "value": "d", "readonly": True}
```

```python
# test_validation.py, inside test_dashboard_params_errors_name_the_param's ws() block
assert ws("workspace.w", kind="text", readonly=True) is None
assert ws("workspace.w", kind="text", readonly="yes") == "invalid params[0] 'workspace.w' readonly must be true or false"
assert ws("note", kind="text", readonly=True) == "invalid params[0] 'note' only a workspace param can be readonly"
```

Existing assertions on resolved dicts (equality on `{name, kind, options, value}`) will now fail on the new key: update them to include `"readonly": False`.

- [ ] **Step 3: Failing integration test** in `test_dashboard_queries.py`:

```python
# req: designs/dashboards/workspace-param-readonly-run
def test_a_readonly_workspace_param_ignores_a_carried_value():
    sid = asyncio.run(sessions.create_session()).id
    p = [{"name": "workspace.ro", "kind": "text", "default": "a,b", "readonly": True}]
    run = lambda v, store: asyncio.run(run_dashboard(sid, {}, p, v, store=store))["params"][0]["value"]
    assert run({"workspace.ro": "typed"}, True) == "a,b"   # neither used nor stored
    asyncio.run(workspaces.store_value("default", "ro", "pushed"))
    assert run({"workspace.ro": "typed"}, True) == "pushed"
    assert run({}, False) == "pushed"
```

(Use the session's actual workspace name if the fallback isn't `default`: read it with `sessions.workspace_of(sid)`.)

- [ ] **Step 4: Run** `uv run --group test pytest backend/queryview/test_dashboard_params.py backend/queryview/test_validation.py backend/queryview/test_dashboard_queries.py -q` — expect the new tests to FAIL.

- [ ] **Step 5: Implement.**
  - `Param`: add `readonly: bool = False`.
  - `_parse_entry`: `ro = o.get("readonly", False)`; return `None` unless `ro is True or ro is False`, and when `ro` is true but the name lacks `WORKSPACE_PREFIX`. Pass `readonly=ro` into the text `Param`.
  - `_entry_error`: the two messages above, checked right after `workspace_name_error`.
  - `resolve`'s `settle`: add `"readonly": p.readonly`.
  - `_with_workspace_values`: collect read-only workspace params; for those, drop any carried value (`out.pop(name, None)`), then take the stored one if any, and never store.
  - Update the `dashboard_params.py` docstring line on workspace params.

- [ ] **Step 6: Run** the three files, then `uv run --group test pytest backend/queryview scripts -q` — PASS.

- [ ] **Step 7: Commit** `Workspace params: readonly: true takes no value from a run`.

---

### Task 2: `PUT /api/workspaces/{workspace}/values/{name}`

**Files:**
- Modify: `backend/queryview/app.py` (after the `/api/workspaces` routes, ~line 835)
- Modify: `docs/architecture/api.md` (Workspaces table, under `<!-- req: workspaces -->`), `docs/user_guide/dashboard.md` (new `### Pushing a value` under "Workspace parameters")
- Test: `backend/queryview/test_api_workspaces.py`, `e2e/widgets.spec.ts` (Task 3 adds the browser test)

**Interfaces:**
- Consumes: `workspaces.resolve(name) -> WorkspaceRec` (raises `WorkspaceError` 404), `workspaces.store_value(workspace, name, value)`, `dashboard_params.workspace_name_error`, `WORKSPACE_PREFIX`, `MAX_TEXT_PARAM`, `app._read_json`, `app._status_error`.
- Produces: `PUT /api/workspaces/{workspace}/values/{name}` body `{value: str}` → `{ok: true}`; `400` bad name / non-string or too-long value / bad body; `404` unknown workspace.

- [ ] **Step 1: Docs.** `api.md`: one row in the Workspaces table: `PUT | /api/workspaces/{name}/values/{param} | {value} | Set a workspace parameter (param without workspace.), as an outside script does: {ok}; bad param name, non-string or over-10 000-char value → 400; unknown workspace → 404.` `dashboard.md`: `### Pushing a value` under `<!-- req: workspace-param-push -->` — a script sets the value with that PUT (link to `api.md#workspaces`), pages pick it up on their next open or re-run; then the cron example from the spec, with `sales_reporting` / `queryview.example.internal`.

- [ ] **Step 2: Failing system test** in `test_api_workspaces.py`:

```python
# req: architecture/api/workspaces
def test_put_a_workspace_value():
    c = TestClient(app)
    url = "/api/workspaces/default/values/pushed_list"
    assert c.put(url, json={"value": "alpha,beta"}).json() == {"ok": True}
    sid = asyncio.run(sessions.create_session()).id
    params = [{"name": "workspace.pushed_list", "kind": "text", "readonly": True}]
    r = TestClient(app, headers={"X-QV-Session": sid}).post("/api/runqueries", json={"queries": {}, "params": params})
    assert r.json()["params"][0]["value"] == "alpha,beta"
    assert c.put("/api/workspaces/default/values/a-b", json={"value": "x"}).status_code == 400
    assert c.put(url, json={"value": 3}).status_code == 400
    assert c.put(url, json={}).status_code == 400
    assert c.put(url, content=b"not json").status_code == 400
    assert c.put(url, json={"value": "x" * 10_001}).status_code == 400
    assert c.put("/api/workspaces/no_such_ws/values/pushed_list", json={"value": "x"}).status_code == 404
```

(Imports at top: `asyncio`, `queryview.sessions`.) Add `# req: user_guide/dashboard/workspace-param-push` only in the e2e test (Task 3), not here.

- [ ] **Step 3: Run** `uv run --group test pytest backend/queryview/test_api_workspaces.py -q` — FAIL (405).

- [ ] **Step 4: Implement** `workspaces_put_value(name: str, param: str, request: Request)` in `app.py`: validate `param` with `workspace_name_error(WORKSPACE_PREFIX + param, "text")`, body via `_read_json`, `value` a `str` of length ≤ `MAX_TEXT_PARAM`; `await workspaces.resolve(name)` (catch `WorkspaceError` → `_status_error`); `await workspaces.store_value(name, param, value)`; return `{"ok": True}`. Errors as `{"ok": False, "message": ...}`, like `workspaces_create`.

- [ ] **Step 5: Run** the file, then the full backend suite — PASS.

- [ ] **Step 6: Commit** `Workspace params: an outside script sets one with PUT .../values/{name}`.

---

### Task 3: Read-only box, browser test, viewer note

**Files:**
- Modify: `frontend/src/core/dashboard/params.ts` (`ResolvedParam`), `frontend/src/core/widgets/ParamSelect.tsx` (text `<input>`)
- Modify: `docs/user_guide/viewer_server.md:25-26`
- Test: `e2e/widgets.spec.ts`

**Interfaces:**
- Consumes: resolved params carry `readonly: boolean` (Task 1); the PUT (Task 2).
- Produces: `ResolvedParam.readonly?: boolean` (optional: the viewer and older replies may omit it).

- [ ] **Step 1: Docs.** `viewer_server.md`: extend the workspace-param line — a read-only one opens on its `default` too, and its box stays read-only.

- [ ] **Step 2: Failing acceptance test** in `e2e/widgets.spec.ts`, after the existing workspace-param test, same helpers (`connect`, `openDashboard`, `api`, `uid`):

```ts
// req: user_guide/dashboard/workspace-param-push, user_guide/dashboard/workspace-param-readonly
test("a pushed workspace value shows in a read-only box", async ({ page, seeds, baseURL }) => {
  await connect(page, DUCK, await seeds.duckdb());
  const key = `p_${uid()}`;
  await api(`${baseURL}/api/workspaces/default/values/${key}`, { method: "PUT", json: { value: "pushed" } });
  const frame = await openDashboard(page, baseURL, {
    name: `pushed ${key}`,
    html: `<qv-param name="workspace.${key}"></qv-param><b id="v" data-qv-query="q" data-qv-column="v"></b>`,
    queries: { q: `SELECT {workspace.${key}} AS v` },
    params: [{ name: `workspace.${key}`, kind: "text", default: "seeded", readonly: true }],
  });
  await expect(frame.locator("#v")).toHaveText("pushed");
  const box = frame.getByTestId("qv-param");
  await expect(box).toHaveValue("pushed");
  await expect(box).not.toBeEditable();
});
```

Check `api()` in `e2e/fixtures.ts` takes a `method`; extend it there if not. Use the test's actual workspace name if not `default`.

- [ ] **Step 3: Run** `npm run build:e2e && npx playwright test e2e/widgets.spec.ts -g "pushed" --trace off` (databases via the `claudeai-run` skill) — FAIL on `not.toBeEditable`.

- [ ] **Step 4: Implement.** `ResolvedParam`: add `readonly?: boolean`. `ParamSelect` text input: `readOnly={param.readonly}` (stays focusable and selectable, unlike `disabled`).

- [ ] **Step 5: Go up.** In parallel: `uv run --group test pytest backend/queryview scripts`, `npm test -w frontend`, `npx playwright test e2e/widgets.spec.ts e2e/acceptance.spec.ts --trace off`; then `uv run python scripts/vmodel_check.py --strict` — all PASS / exit 0. Run the `devpowers:shortify` checklist on every doc page touched.

- [ ] **Step 6: Commit** `Workspace params: a read-only one draws a read-only box`.
