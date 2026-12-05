# Hooks Agent Tools Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An agent lists, drafts and tries hooks through MCP: `push_hook` lands a draft on the `/hooks` page, `run_hook` runs one for the agent, `list_hooks` names the saved ones; the user still names and saves.

**Architecture:** Three tools in `mcp_server.py`, shaped like `list_dashboards`, `push_dashboard` and `run_dashboard`. A push sends a `hook` event down the remote channel; `App.tsx` routes it to `HooksView`, which shows it as an unsaved edit. A folder is read with the dashboard folder's safety rules, through one shared reader.

**Tech Stack:** Python 3.11, MCP server, pytest; React 19, TypeScript, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-04-hooks-design.md`, "Agent tools". Plan 2 of 3; plan 1 is `2026-12-04-hooks-core.md`.

## Global Constraints

- The naming and saving rule holds: the agent drafts and edits, the user names and saves; no tool saves, renames or deletes.
- `push_hook(session_id, script?, every?, env?, name?, dir?)` → `{ok, pushed, message}`. Without `name` the push is an unnamed draft; `name` must be one `list_hooks` returns, else `_NEW_NAME` with `kind="hook"`. `dir` with `script` is refused: `pass either `script`, or `dir``.
- `run_hook(session_id, script?, env?, dir?)` → `{ok: true, value}` or `{ok: false, message}`; stores nothing, sends nothing to the browser.
- `list_hooks(session_id?)` → `{hooks: [{name, every, updated_at}]}`, scoped to the session's workspace like `list_dashboards`.
- A folder holds `hook.py` and optionally `meta.yaml` (`name`, `every`, `env`); inline `name`, `every` and `env` win over `meta.yaml`. Same refusals as a dashboard folder: relative path, inside the data dir, a symlink, a non-file, over 5,000,000 bytes, not UTF-8.
- A push is refused with `blocked, user editing` while the human holds the edit lock (remote.push already does this).
- Repo rules as in plan 1: `uv run`, imports at top, no `__all__`, invented names, no AI attribution; load the project `vmodel` skill; `scripts/vmodel_check.py --strict` exits 0 after every task.

## Review Focus

1. **A push naming a saved hook with only `every`:** the draft keeps the saved script and env; the page shows **Save** enabled, not **Saved**. Tests in Tasks 1 and 2.
2. **A push the page receives while showing another hook:** it switches to the pushed hook; nothing of the old one leaks in. Test in Task 2.
3. **`dir` pointing at a dashboard folder (no `hook.py`):** one-line refusal naming `hook.py`. Test in Task 1.
4. **A pushed `every` or `env` of the wrong type** (`"600"`, `"A"`): refused with `hook_fields_error`'s text, nothing pushed. Test in Task 1.
5. **`run_hook` with `dir` whose `meta.yaml` names `env`:** the run gets that env; an inline `env` wins. Test in Task 1.

## File Structure

| File | Responsibility |
|---|---|
| `backend/queryview/hooks.py` | `hook_body_error` split out of `hook_fields_error`; `hook_from_files` (also plan 3's git reader). |
| `backend/queryview/mcp_server.py` | `list_hooks`, `push_hook`, `run_hook`; `_read_dir` shared by the dashboard and hook folder readers. |
| `backend/queryview/test_mcp_hooks.py` (new) | The tools. |
| `frontend/src/app/App.tsx`, `frontend/src/app/HooksView.tsx`, `frontend/src/app/hooks.ts` | The `hook` event and its draft. |
| `docs/architecture/mcp.md`, `docs/user_guide/hooks.md`, `docs/user_guide/mcp.md`, `backend/queryview/skills/queryview/SKILL.md` | Docs. |

---

### Task 1: The three tools

**Files:**
- Modify: `backend/queryview/hooks.py`, `backend/queryview/test_hooks.py`, `backend/queryview/mcp_server.py`, `docs/architecture/mcp.md`
- Create: `backend/queryview/test_mcp_hooks.py`

**Interfaces:**
- Produces:
  - `hooks.hook_body_error(script: object, every: object, env: object) -> str | None`; `hook_fields_error` becomes `hook_name_error(name) or hook_body_error(...)`.
  - `hooks.HOOK_FILES = ("hook.py", "meta.yaml")`.
  - `hooks.hook_from_files(texts: dict[str, str]) -> dict[str, Any]`: `{name: str | None, script, every: object | None, env: object | None}` from `hook.py` and an optional `meta.yaml` (absent or empty: all three `None`); a `meta.yaml` that is not a mapping raises `ValueError("meta.yaml must be a mapping")`.
  - `mcp_server._read_dir(path: str, files: tuple[str, ...], optional: set[str]) -> dict[str, str]`: the safety loop of `_read_dashboard_dir`, which now calls it.
  - The `hook` event: `{"type": "hook", "name": str, "script": str, "every": int, "env": list[str]}`; `name` is `""` for a new draft.

- [ ] **Step 1: Write the statements**

`docs/architecture/mcp.md`, after `run-dashboard`: `<!-- req: push-hook -->` (the push, its draft, `name`, `dir`, the refusals), `<!-- req: run-hook -->`, and `list_hooks` beside `list_dashboards`.

- [ ] **Step 2: Write the failing tests**

`test_hooks.py` (unit, no ID): `hook_from_files` with and without `meta.yaml`; a `meta.yaml` list raises.

`test_mcp_hooks.py`, each naming `architecture/mcp/push-hook` or `architecture/mcp/run-hook`; sessions from `test_mcp_connections._run` and `sessions.create_session`, the channel from `remote.register` / `remote.next_message` as `test_mcp_scripts.py` does; hooks wiped with `wipe_workspace_entities`.

```python
def test_a_new_draft_is_pushed_unnamed(): ...          # push_hook(rid, script=OK) -> ok; message == {"type": "hook", "name": "", "script": OK, "every": 600, "env": []}
def test_a_named_push_edits_the_saved_hook(): ...      # saved (OK, 900, ["A"]); push_hook(rid, every=60, name=...) -> script OK, every 60, env ["A"]
def test_an_unsaved_name_is_refused(): ...             # message == _NEW_NAME.format(kind="hook", name="nope"); nothing queued
def test_bad_fields_are_refused(): ...                 # every="600", env="A", script="  ": hook_fields_error's text
def test_a_folder_is_read(tmp_path): ...               # hook.py + meta.yaml {every: 120, env: [A]}; inline every=60 wins
def test_folder_refusals(tmp_path): ...                # dir + script; relative dir; a folder without hook.py ("cannot read hook.py")
def test_blocked_while_the_user_edits(): ...           # remote.acquire(rid, "human"): "blocked, user editing"
def test_run_hook_returns_the_value_and_stores_nothing(): ...  # value "alpha,beta"; list_hooks empty
def test_run_hook_reports_a_failure(): ...             # {"ok": False, "message": "ValueError: bad feed"}
def test_run_hook_takes_env_from_the_folder(tmp_path, monkeypatch): ...  # meta env [WATCH_REGION]; inline env=[] wins
def test_list_hooks_is_the_sessions_workspace(): ...   # names and every, no script
```

- [ ] **Step 3: Run them and see them fail**

Run: `uv run --group test pytest backend/queryview/test_mcp_hooks.py backend/queryview/test_hooks.py -q`
Expected: FAIL on the missing tools and helpers.

- [ ] **Step 4: Implement**

`push_hook`: resolve `dir` (via `_read_dir(dir, HOOK_FILES, {"meta.yaml"})` then `hook_from_files`), merge inline over folder over the saved hook (when `name`) over `NEW_HOOK`'s `every` 600 and `env` []; `script` is required when there is no `name`; check `hook_body_error`; `remote.push(session_id, event)`. `run_hook`: same folder merge for `script` and `env`, then `hook_run.run_script(script, env, hook_run.make_host())`, `HookError` to `{ok: False, message}`. Docstrings follow `push_dashboard`'s: what the draft is, who saves, the folder layout.

- [ ] **Step 5: Run the tests and the MCP suites**

Run: `uv run --group test pytest backend/queryview/test_mcp_hooks.py backend/queryview/test_hooks.py backend/queryview/test_mcp_dashboards.py backend/queryview/test_mcp_mount.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add backend/queryview docs/architecture/mcp.md
git commit -m "Hooks: list_hooks, push_hook and run_hook for agents"
```

---

### Task 2: The page takes a push

**Files:**
- Modify: `frontend/src/app/hooks.ts`, `frontend/src/app/HooksView.tsx`, `frontend/src/app/App.tsx`, `e2e/hooks.spec.ts`, `docs/user_guide/hooks.md`, `docs/user_guide/mcp.md`, `backend/queryview/skills/queryview/SKILL.md`

**Interfaces:**
- Consumes: the `hook` event (Task 1).
- Produces: `hooks.ts` `type HookPush = { name: string; script: string; every: number; env: string[] }`; `HooksView` props `{ remoteId, pushed: HookPush | null, onPushConsumed: () => void }`.

- [ ] **Step 1: Write the statements**

`docs/user_guide/hooks.md`: an "Agent pushes" section, `<!-- req: agent-push -->`: a push opens `/hooks` on the draft, unsaved; a named push opens that hook with the agent's changes; Save is yours; focus in the script blocks a push. `docs/user_guide/mcp.md` "Naming and saving": one line that the rule holds for hooks. `SKILL.md`: the hook workflow in three lines (`list_hooks`, `run_hook` until it returns what you want, `push_hook`; never claim it is saved).

- [ ] **Step 2: Write the failing browser test**

```ts
// req: user_guide/hooks/agent-push
test("an agent's push lands on the page as a draft", ...)
// armRemote; mcpCall push_hook {session_id, script: OK, every: 120}: the page is /hooks, hook-script holds OK,
// hook-every 120, hook-select "" (New hook), hook-save enabled. Save it (dialog name), then
// push_hook {name, every: 300}: hook-select is the name, hook-every 300, hook-script still OK, hook-save says "Save".
```

- [ ] **Step 3: Run it and see it fail**

Run: `npx playwright test e2e/hooks.spec.ts --trace off -g "agent"`
Expected: FAIL: the page never opens `/hooks`.

- [ ] **Step 4: Implement**

`App.tsx`: `on<HookPush>('hook', ...)` beside `dashboard`: `setHookPush`, toast `Agent updated the hook`, `navigate('/hooks')`; pass `pushed`/`onPushConsumed` to `HooksView`. `HooksView`: apply a push once (the `appliedPush` ref of `ScriptsView`): with a name, `stored` is the saved hook from `getHook` and the fields the push's; without, `stored` is `null` and the fields the push's.

- [ ] **Step 5: Run every suite**

Run side by side: `npm test -w frontend`, `npm run lint -w frontend`, `uv run --group test pytest backend/queryview scripts -q`, `npx playwright test e2e/hooks.spec.ts e2e/acceptance.spec.ts e2e/remote.spec.ts --trace off`, `uv run python scripts/vmodel_check.py --strict`.
Expected: all PASS, the checker exits 0.

- [ ] **Step 6: Commit**

```bash
git add frontend e2e docs backend/queryview/skills
git commit -m "Hooks: an agent's push opens the Hooks page on a draft"
```
