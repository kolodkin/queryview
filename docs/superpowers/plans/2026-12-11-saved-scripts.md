# Saved Scripts Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Name and save the Scripts page's text per workspace, backed by git sync and YAML export, and remove **Open in Dashboard**.

**Architecture:** A `scripts` table and store module that copy `hooks.py`, the hook's three git actions and merge-in repeated for `scripts/{name}/script.sql`, `/api/scripts` routes that copy `/api/hooks`, and the Hooks page's header controls on `ScriptsView`. The shown script's name lives in the session view state beside the text, not in the URL.

**Tech Stack:** FastAPI, SQLModel, Alembic, React 19 + TypeScript, Playwright, pytest.

**Spec:** `docs/superpowers/specs/2026-12-11-saved-scripts-design.md`

## Global Constraints

- Load the project `vmodel` skill and `devpowers:vmodel` before any doc, test or code: each task writes the statement, then a failing test naming its ID, then the code.
- Hooks' behavior and tests stay unchanged. Where a hook helper in `gitsync.py` fits a script as is, pass it the kind's folder and file names; do not rewrite `hooks.py`.
- Name rule: `re.fullmatch(_IDENT, name)` from `dashboard_params`; error `script name is letters, digits and _`.
- Text rule: a non-blank string of at most `MAX_SQL = 100_000` characters; errors `sql is required`, `sql is longer than 100,000 characters`.
- Git layout: `scripts/{name}/script.sql`, the text verbatim. Commit subjects: `store script <name>`, `rename script <old> → <new>`, `delete script <name>`.
- Opening a script never runs it. An agent push never stores or commits.
- Python: imports at the top, no `__all__`, run with `uv run`. Example names are invented (`staging_orders`).
- Commit messages carry no AI attribution trailers.
- Docs follow the project `vmodel` house style and end with the `devpowers:shortify` checklist.

## Review Focus

- The session names a script that no longer exists (deleted in another session): the page shows the scratchpad and keeps the text. Test in Task 4.
- **Delete** while the text has unsaved edits: the script goes, the text stays on the scratchpad. Test in Task 4.
- A **Save** the remote refuses: the error shows, the button still reads **Save**, and `GET /api/scripts/{name}` is unchanged. Test in Task 2.
- A text over 100,000 characters: **Save** shows the server's reason and the textbox keeps the text. API test in Task 2.
- `push_script` with `run=True` while a saved script is shown: the select returns to **New script**, the pushed text runs, the saved script is unchanged. Test in Task 4.

---

### Task 1: The script store

**Files:**
- Create: `backend/queryview/saved_scripts.py`, `backend/queryview/test_saved_scripts.py`, `backend/queryview/migrations/versions/c3e5a7b9d1f2_scripts.py`
- Modify: `backend/queryview/migrations/env.py` (import the module, as line 14 does hooks), `backend/queryview/workspaces.py:86,197,225` (a `_scripts_table` in both tuples), `backend/queryview/test_migrations.py:30` (add `"scripts"`), `backend/queryview/test_workspaces.py`, `docs/architecture/storage.md`

**Interfaces:**
- Produces, in `saved_scripts.py`:
  - `MAX_SQL = 100_000`, `SCRIPT_FILES = ("script.sql",)`
  - `script_name_error(name: object) -> str | None`
  - `script_fields_error(name: object, sql: object) -> str | None`
  - `async upsert_script(name: str, sql: str, *, workspace_id: int) -> None`
  - `async get_script(name: str, workspace_id: int) -> dict | None` → `{name, sql, updated_at}`
  - `async list_scripts(workspace_id: int) -> list[dict]` → `{name, updated_at}`, ordered by name
  - `async all_scripts() -> list[dict]` → `get_script`'s shape plus `workspace_id`, `workspace`
  - `async rename_script(old: str, new: str, *, workspace_id: int) -> None` (`KeyError` missing, `ValueError` taken)
  - `async delete_script(name: str, *, workspace_id: int) -> None` (`KeyError` missing)

- [ ] **Step 1: State it.** In `docs/architecture/storage.md`, after the hooks statement:

```md
<!-- req: scripts -->
A saved script is one row of `scripts`: `workspace_id`, `name`, `sql` and
`updated_at`, unique per workspace and name. The rows follow a renamed
workspace and, like dashboards and hooks, keep it from being deleted.
```

- [ ] **Step 2: Write failing tests** in `test_saved_scripts.py`, copying `test_hooks.py`'s `_run` and fixtures, each under `# req: architecture/storage/scripts`:

```python
def test_upsert_get_list(default_ws_id):
    _run(upsert_script("b_load", "SELECT 2", workspace_id=default_ws_id))
    _run(upsert_script("a_clean", "DELETE FROM staging_orders", workspace_id=default_ws_id))
    _run(upsert_script("b_load", "SELECT 3", workspace_id=default_ws_id))
    assert _run(get_script("b_load", default_ws_id))["sql"] == "SELECT 3"
    assert [s["name"] for s in _run(list_scripts(default_ws_id))] == ["a_clean", "b_load"]
    assert "sql" not in _run(list_scripts(default_ws_id))[0]

def test_rename_and_delete(default_ws_id):
    # rename onto a taken name -> ValueError; a missing one -> KeyError;
    # delete then get -> None; delete again -> KeyError

def test_fields_error():
    assert script_fields_error("a b", "SELECT 1") == "script name is letters, digits and _"
    assert script_fields_error("ok", "  ") == "sql is required"
    assert script_fields_error("ok", "x" * 100_001) == "sql is longer than 100,000 characters"
    assert script_fields_error("ok", "x" * 100_000) is None
```

  In `test_workspaces.py`, beside the hook case: a workspace holding one script is not deletable and counts one entity.

- [ ] **Step 3: Run** `uv run --group test pytest backend/queryview/test_saved_scripts.py backend/queryview/test_migrations.py backend/queryview/test_workspaces.py`. Expected: FAIL on import of `saved_scripts`.

- [ ] **Step 4: Implement.** `saved_scripts.py` as `hooks.py` without `every`/`env`; model `SavedScript`, `__tablename__ = "scripts"`, constraint `uq_scripts_ws_name`. Migration `c3e5a7b9d1f2`, `down_revision = "b2d4f6a8c0e1"`, the hooks migration's shape with columns `id, name, workspace_id, sql, updated_at` and index `ix_scripts_name`.

- [ ] **Step 5: Run** the Step 3 command. Expected: PASS.

- [ ] **Step 6: Commit** `Add the saved script store`.

### Task 2: Git sync and the API

**Files:**
- Modify: `backend/queryview/gitsync.py` (beside the hook block at 369-440, 482, 734-800), `backend/queryview/app.py` (after the hooks routes, ~801), `backend/queryview/test_gitsync.py`, `docs/architecture/api.md`
- Create: `backend/queryview/test_api_scripts.py`

**Interfaces:**
- Consumes: Task 1's store functions.
- Produces, in `gitsync.py`: `script_reldir(name) -> str` (`scripts/{name}`), `async save_script(ws, s: dict) -> dict` (`s` is `{name, sql}`), `async rename_script(ws, old, new) -> dict`, `async delete_script(ws, name) -> dict`; the merge-in imports scripts, reported as `{"kind": "script", "name": ...}`.
- Produces routes: `GET /api/scripts`, `GET /api/scripts/{name}`, `POST /api/scripts` `{name, sql, workspace?}`, `POST /api/scripts/{name}/rename` `{new_name, workspace?}`, `DELETE /api/scripts/{name}`; replies and statuses as the hooks rows of `api.md` (no `last_run`, no `/run`).

- [ ] **Step 1: State it.** In `docs/architecture/api.md`, a `<!-- req: scripts-api -->` section after hooks: one sentence that a saved script is scoped like a hook, then the five-row table in the hooks table's format.

- [ ] **Step 2: Write failing tests.** `test_api_scripts.py` copies `test_api_hooks.py`'s client setup, under `# req: architecture/api/scripts-api`:

```python
def test_save_get_list_rename_delete(client):
    assert client.post("/api/scripts", json={"name": "load", "sql": "SELECT 1"}).json()["ok"]
    assert client.get("/api/scripts/load").json()["sql"] == "SELECT 1"
    assert [s["name"] for s in client.get("/api/scripts").json()["scripts"]] == ["load"]
    assert client.post("/api/scripts/load/rename", json={"new_name": "load2"}).json()["ok"]
    assert client.get("/api/scripts/load").status_code == 404
    assert client.delete("/api/scripts/load2").json()["ok"]
    assert client.delete("/api/scripts/load2").status_code == 404

def test_refusals(client):
    # 400 + reason: name "a b"; blank sql; sql of 100_001 chars
    # rename: bad new_name -> 400, unknown -> 404, taken -> 409
```

  In `test_gitsync.py`, beside the hook cases and using `git_env`, under `# req: architecture/api/scripts-api`:

```python
def test_script_save_rename_delete_commit(git_env, default_ws_id):
    # save -> remote holds scripts/load/script.sql == the sql, subject "store script load"
    # rename -> scripts/load2/script.sql, old folder gone, "rename script load → load2"
    # delete -> folder gone, "delete script load2"

def test_sync_imports_missing_script_only(git_env, default_ws_id):
    # a script committed to the remote by hand is imported on sync;
    # a local script differing from the remote's copy is kept, no conflict listed;
    # a folder named "a b", or one with blank script.sql, is skipped

def test_save_refused_by_remote_stores_nothing(git_env, default_ws_id):
    # break the remote (as the hook/dashboard test does), save -> GitSyncError,
    # get_script still returns the previous text
```

- [ ] **Step 3: Run** `uv run --group test pytest backend/queryview/test_api_scripts.py backend/queryview/test_gitsync.py`. Expected: FAIL, 404 on `/api/scripts` and no `save_script`.

- [ ] **Step 4: Implement.** Repeat the hook block for scripts: agreed key `script/{name}`, object id of `script.sql`, validation by `script_fields_error`. Update the module docstring and the "outside `dashboards/` and `hooks/`" filter to include `scripts/`. Routes mirror `hooks_*` in `app.py`, wrapped in `_gitsync_json`.

- [ ] **Step 5: Run** the Step 3 command, then `uv run --group test pytest backend/queryview/test_api_hooks.py backend/queryview/test_api_gitsync.py`. Expected: PASS, hooks untouched.

- [ ] **Step 6: Commit** `Commit saved scripts to git and serve /api/scripts`.

### Task 3: YAML export and import

**Files:**
- Modify: `backend/queryview/yamlio.py` (148-268), `backend/queryview/test_yamlio.py`, `backend/queryview/test_api_export_import.py`, `docs/architecture/api.md:131-132`

**Interfaces:**
- Consumes: Task 1's `all_scripts`, `get_script`, `script_fields_error`, `upsert_script`.
- Produces: `GET /api/export?kind=script&name=` → `{name}.script.yaml` holding `kind: script`, `name`, `sql`; a workspace document gains `scripts:` only when it has any; `POST /api/import` replies `{ok, kind, dashboards, hooks, scripts}`.

- [ ] **Step 1: Edit the statement.** In `api.md`'s export and import rows add `kind=script`, the filename and the `scripts` count. Keep the existing req slug.

- [ ] **Step 2: Write failing tests** beside the hook cases in both test files, naming the export/import ID those cases name:

```python
def test_script_round_trip(...):
    # export kind=script -> filename "load.script.yaml", text has "kind: script"
    # change the script, import the export -> sql restored, reply scripts == 1

def test_workspace_document_carries_scripts(...):
    # export kind=workspace lists it under "scripts"; a workspace without any has no key
    # importing the document into an empty workspace -> scripts == 1

def test_import_refuses_bad_script(...):
    # name "a b" -> 400 naming "script name is letters, digits and _"
    # kind "widget" -> 400 "malformed document: kind must be 'dashboard', 'hook', 'script' or 'workspace'"
```

- [ ] **Step 3: Run** `uv run --group test pytest backend/queryview/test_yamlio.py backend/queryview/test_api_export_import.py`. Expected: FAIL on the new cases.

- [ ] **Step 4: Implement** `script_to_data` / `script_from_data` beside the hook pair and thread `scripts` through parse, export and `import_text` as hooks are.

- [ ] **Step 5: Run** the Step 3 command. Expected: PASS.

- [ ] **Step 6: Commit** `Export and import saved scripts as YAML`.

### Task 4: The Scripts page

**Files:**
- Create: `frontend/src/app/savedScripts.ts`
- Modify: `frontend/src/app/ScriptsView.tsx`, `frontend/src/app/DashboardView.tsx:312-320`, `frontend/src/app/yamlio.ts:7-13`, `backend/queryview/mcp_server.py:130-147` (docstring only), `e2e/scripts.spec.ts`, `e2e/fixtures.ts`, `docs/user_guide/scripts.md`, `docs/user_guide/session.md:27`, `docs/user_guide/mcp.md`

**Interfaces:**
- Consumes: Task 2's routes, Task 3's `kind=script`.
- Produces, in `savedScripts.ts`, as `hooks.ts` does for hooks: `type SavedScript = { name: string; sql: string }`, `listScripts(workspace)`, `getScript(workspace, name)`, `saveScript(workspace, script)`, `renameScript(workspace, name, newName)`, `deleteScript(workspace, name)`.
- Produces test ids: `script-select`, `script-save`, `script-rename`, `script-delete`; `yaml-export` / `yaml-import` come with `ExportImportControls kind="script"`.

- [ ] **Step 1: State it** in `docs/user_guide/scripts.md`:
  - a new section "Save a script" under `<!-- req: saved-scripts -->`: the header controls; **Save** names the scratchpad's text and refuses a taken name; picking a script replaces the text without running it, after a confirm when the text shown is unsaved and not empty; **Rename**; **Delete** leaves the text on the scratchpad; scripts are per workspace and list for every connection;
  - redraw the layout sketch with the header row and without **Open in Dashboard** (`devpowers:ascii-sketch`);
  - delete the **Open in Dashboard** bullet; the row-cap paragraph ends "or paste the statement into a dashboard's **New query**"; the opening paragraph's "no saved names" goes;
  - "Session": the text and the shown script's name are session state;
  - "Agent pushes": a push lands on the scratchpad and never changes a saved script; an unfocused page's unsaved text is replaced.
  - `session.md:27` reads "the script text and the saved script shown"; `mcp.md` gets one line beside the hooks rule.

- [ ] **Step 2: Write failing e2e tests** in `e2e/scripts.spec.ts`, on DuckDB, each under `// req: user_guide/scripts/saved-scripts`. Add `saveScriptAs(page, name)` (accepts the name prompt, waits for **Saved**) and `dropScript(baseURL, name)` to `e2e/fixtures.ts`.

```ts
test("a script saves, reopens without running, renames and deletes", ...)
// fill "CREATE TABLE t_<uid> (id INTEGER)", saveScriptAs -> script-save reads "Saved", select value is the name
// pick "" (New script) -> scripts-input empty; pick the name -> text back,
//   scripts-status absent, and the table does not exist (run "SELECT * FROM t_<uid>" -> Failed)
// reload -> same name selected, same text
// rename via prompt -> select value is the new name; delete (accept confirm) ->
//   select "" and scripts-input still holds the text

test("unsaved text is confirmed before a pick replaces it", ...)
// save "a", type more, pick New script: dismiss the dialog -> text and select unchanged;
// accept -> scratchpad, empty

test("saving the scratchpad under a taken name is refused", ...)
// expects script-error "A script named “<name>” already exists."

test("a script deleted elsewhere falls back to the scratchpad", ...)
// save, type an edit, DELETE /api/scripts/<name> by request, reload -> select "", text kept

test("an agent push lands on the scratchpad", ...)
// save "a" and blur; push_script(sql "SELECT 42", run true) via the fixtures MCP client
// -> select "", scripts-output shows 42, GET /api/scripts/a still returns the saved sql
```

  Remove the three `scripts-open-dashboard` assertions (lines 71, 87-93, 167) and the dashboard hand-over that follows them.

- [ ] **Step 3: Run** `npm run build:e2e && npx playwright test e2e/scripts.spec.ts --trace off` (start the databases with the `claudeai-run` skill). Expected: the new tests FAIL on missing `script-select`.

- [ ] **Step 4: Implement.**
  - `ScriptsView`: session view `scripts` holds `{sql, name}`; state `stored: SavedScript | null`; `saved = stored !== null && stored.sql === sql`. On mount with a session `name`, `getScript`; a miss clears the name and keeps the text. Header row as `HooksView` 191-241 without Every/Env. Prompts and messages: `Save script as (name):`, `A script named “<name>” already exists.` (check a fresh `listScripts`), `Replace the unsaved script text?`, `Rename script to:`, `Delete script “<name>”?`; errors in `data-testid="script-error"`. Picking clears results, error and the failed mark. A push clears the name before `edit(pushed.sql)`. After an Import, refresh the list and `stored`; leave the textbox.
  - Remove the **Open in Dashboard** button and `useNavigate`; in `DashboardView` drop the `location.state` read so `?new` calls `newQuery('', true)`, and fix the comment above it.
  - `yamlio.ts`: `ExportKind` gains `'script'`, the import result gains `scripts?: number`.
  - `push_script` docstring: add "The text lands on the unnamed scratchpad; a saved script is never changed."

- [ ] **Step 5: Run** `npm run lint -w frontend && npm test -w frontend`, then the Step 3 command. Expected: PASS.

- [ ] **Step 6: Commit** `Save, open, rename and delete scripts on the Scripts page`.

### Task 5: Git and YAML from the page

**Files:**
- Modify: `e2e/scripts.spec.ts`, `e2e/fixtures.ts`, `e2e/hooks.spec.ts`, `docs/user_guide/gitsync.md`, `docs/user_guide/export-import.md`

**Interfaces:**
- Consumes: Task 4's page and helpers; `gitConfigured` and `remoteText`, moved from `e2e/hooks.spec.ts` into `e2e/fixtures.ts` and imported by both specs.

- [ ] **Step 1: State it.**
  - `gitsync.md`: after the hooks block, `<!-- req: scripts-in-git -->` with the `scripts/{name}/script.sql` layout and one paragraph: the three actions commit as a hook's do; a sync imports a script the workspace lacks; one you have is never overwritten or a conflict; a script the repo lacks reaches it on its next **Save**. Add the three subjects to the "Committing" table, `scripts/` to the merge-in's ignore sentence, and `scripts.md` to Related docs.
  - `export-import.md`: `<!-- req: script-yaml -->` beside the hook statement, a `kind: script` example (`name: load_staging`, `sql: DELETE FROM staging_orders`), `scripts:` in the workspace example, and "scripts" in the overwrite sentence.

- [ ] **Step 2: Write failing e2e tests** in `e2e/scripts.spec.ts`:

```ts
// req: user_guide/gitsync/scripts-in-git
test("a synced workspace commits its scripts", ...)
// skip unless gitConfigured; save -> remoteText(`scripts/${name}/script.sql`) equals the text;
// delete -> remoteText is null

// req: user_guide/export-import/script-yaml
test("a script exports and imports as YAML", ...)
// export -> `${name}.script.yaml` containing "kind: script";
// change and save the script, import the file -> yaml-import reads "Imported",
// script-save reads "Save" (the textbox kept the newer text), GET /api/scripts/<name> returns the exported sql
```

- [ ] **Step 3: Run** `npx playwright test e2e/scripts.spec.ts e2e/hooks.spec.ts --trace off`. Expected: PASS if Tasks 2-4 are complete (these prove statements already built); a failure goes back down to the task that owns it.

- [ ] **Step 4: Commit** `Document and prove scripts in git and YAML`.

### Task 6: Go up, and remove the plan

**Files:**
- Delete: `docs/superpowers/plans/2026-12-11-saved-scripts.md`, `docs/superpowers/specs/2026-12-11-saved-scripts-design.md`

- [ ] **Step 1: Run every suite**, side by side:
  - `uv run --group test pytest backend/queryview scripts`
  - `npm run lint -w frontend && npm test -w frontend`
  - `npm run build:e2e && npm run e2e -- --trace off`
  - `uv run python scripts/vmodel_check.py --strict`

  Expected: all pass, the checker exits 0.

- [ ] **Step 2: Run** `grep -rn "Open in Dashboard\|scripts-open-dashboard\|saved-scripts-design\|2026-12-11-saved-scripts" --exclude-dir=node_modules --exclude-dir=dist .` Expected: no output after the two files are deleted.

- [ ] **Step 3: Commit** `Remove the saved scripts plan and design`.
