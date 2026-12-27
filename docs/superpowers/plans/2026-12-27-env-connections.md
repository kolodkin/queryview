# Connections from environment variables: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** QueryView reads connections from `QV_CONNECTION_<n>_<FIELD>` variables at startup, and `queryview export-env` writes the saved ones out in that form.

**Architecture:** A pure reader turns the environment into validated driver configs through the existing `parse_driver_config`. At startup they are placed in the process-wide in-memory group the agent's connections use, marked `created_by: "env"`, and the shared remove/save code refuses them. The export is a command-line path that decrypts saved, unlocked rows into a new mode-600 file.

**Tech Stack:** Python 3.11, FastAPI lifespan, argparse, python-dotenv (already a dependency), React + Playwright.

**Spec:** `docs/superpowers/specs/2026-12-27-env-connections-design.md`

## Global Constraints

- Prefix is exactly `QV_CONNECTION_`; a variable is `QV_CONNECTION_<n>_<FIELD>`, `<n>` digits, `<FIELD>` upper case. Gaps in `<n>` are allowed.
- `NAME` and `TYPE` are fixed; every other field, lower-cased, is the driver's config key. `READ_ONLY` takes exactly `true` or `false`.
- An error message names the variable and never contains a variable's value (`TYPE` included).
- Nothing about an environment connection is written to disk.
- `created_by` value is exactly `"env"`; the badge text is exactly `env`.
- No new dependency. No Pydantic for connection configs.
- Root `AGENTS.md`: no AI attribution trailers in commits; imports at file top; no `__all__`; `uv run`; invented example names only; never run a full suite locally (run the touched test files, push, let CI run the rest).
- Every task loads the project `vmodel` skill and `devpowers:vmodel` before its docs and tests: statements are tagged `<!-- req: … -->`, a test names the spec statement it proves with `# req: …` (`// req: …` in TypeScript), and `uv run python scripts/vmodel_check.py --strict` must exit 0. Docs edits end with the `devpowers:shortify` checklist.
- Each task adds its own line under **Unreleased → Added** in `CHANGELOG.md`.

## Review Focus

1. An exported password holding `'`, `"`, `\`, `#`, `$`, `=`, a space or a newline must load back unchanged from the file (Task 3, round-trip test).
2. Submitting the Connect form under an environment connection's name must be refused and create no saved row (Task 2).
3. A saved row that no longer decrypts (key changed) must be skipped and named by the export, which still writes the rest (Task 3).
4. A malformed variable (`QV_CONNECTION_NAME`, `QV_CONNECTION_0`, `QV_CONNECTION_0_host`) must stop startup naming it, not be ignored (Task 1).
5. Connections defined in the working folder's `.env` must be read like shell ones (Task 2, `test_main.py`).

## File structure

| File | Responsibility |
|---|---|
| `backend/queryview/env_connections.py` (new) | Read and validate the variables; register them at startup |
| `backend/queryview/connect.py` | Refuse remove/save of an `env` connection; `env_skipped` on cards; `exportable_connections()` |
| `backend/queryview/export_env.py` (new) | The `export-env` command: lines, file, messages |
| `backend/queryview/__main__.py`, `app.py` | Dispatch `export-env`; validate before serving; register in `lifespan` |
| `frontend/src/app/savedConnections.ts`, `controls/AgentBadge.tsx`, `ConnectView.tsx` | Types, `env` badge, hidden controls, warning icon |
| `docs/specs/connect.md`, `docs/user_guide/connect.md`, `docs/user_guide/creds.md`, `docs/specs/mcp.md`, `docs/user_guide/mcp.md` | Docs of record |

---

### Task 1: Read the variables

**Files:**
- Create: `backend/queryview/env_connections.py`, `backend/queryview/test_env_connections.py`
- Modify: `docs/specs/connect.md` (new section **Environment connections**), `CHANGELOG.md`

**Interfaces:**
- Consumes: `connect.parse_driver_config(body) -> (type, config | None, error | None)`, `drivers.DRIVERS`.
- Produces:
  ```python
  PREFIX = "QV_CONNECTION_"
  class EnvConnectionError(Exception): ...   # str(e) is safe to print
  @dataclass(frozen=True)
  class EnvConnection:
      index: int
      name: str
      type: str
      config: DriverConfig
  def read(environ: Mapping[str, str]) -> list[EnvConnection]   # ordered by index
  ```

- [ ] **Step 1: Spec statements.** Add to `docs/specs/connect.md`, section **Environment connections**, one tagged statement each: `connect, env, variables, grouped` (grouping by number, gaps allowed, fields lower-cased into the driver's parser); `connect, env, variables, read only` (`true`/`false` only); `connect, env, startup, invalid` (the faults below stop startup, naming the variable, never a value).

- [ ] **Step 2: Failing tests** in `test_env_connections.py`, each naming its statement:

```python
CH = {"QV_CONNECTION_0_NAME": "warehouse", "QV_CONNECTION_0_TYPE": "clickhouse",
      "QV_CONNECTION_0_HOST": "db.example.internal", "QV_CONNECTION_0_PORT": "8443",
      "QV_CONNECTION_0_PASSWORD": "s3cret"}

def test_reads_one_connection():
    [c] = read({**CH, "PATH": "/bin"})
    assert (c.index, c.name, c.type) == (0, "warehouse", "clickhouse")
    assert (c.config.host, c.config.port, c.config.password) == ("db.example.internal", 8443, "s3cret")

def test_gaps_and_order():      # indexes 7 and 2 -> returned as [2, 7]
def test_read_only_true_false(): # "true" -> True, "false" -> False
```

Faults, parametrized as `(environ, expected message)`; each also asserts `"s3cret" not in str(e)`:

| Environment | Message |
|---|---|
| `CH` without `_0_NAME` | `QV_CONNECTION_0_NAME is required` |
| `_0_NAME` blank | `QV_CONNECTION_0_NAME is required` |
| `CH` without `_0_TYPE` | `QV_CONNECTION_0_TYPE is required` |
| `_0_TYPE=oracle` | `QV_CONNECTION_0_TYPE: unknown connection type` |
| `CH` without `_0_HOST` | `QV_CONNECTION_0: host required` |
| `CH` + `_0_COLOR=red` | `QV_CONNECTION_0_COLOR: unknown field` |
| `CH` + `_0_READ_ONLY=yes` | `QV_CONNECTION_0_READ_ONLY must be true or false` |
| `CH` + a second set at 1 named `warehouse` | `QV_CONNECTION_1_NAME: same name as QV_CONNECTION_0_NAME` |
| `QV_CONNECTION_NAME=x` | `QV_CONNECTION_NAME: expected QV_CONNECTION_<number>_<FIELD>` |
| `QV_CONNECTION_0=x` | same form |
| `QV_CONNECTION_0_host=x` | same form |

- [ ] **Step 3:** Run `uv run --group test pytest backend/queryview/test_env_connections.py`; expect failures on the missing module.

- [ ] **Step 4: Implement `read`.** Match names with `^QV_CONNECTION_(\d+)_([A-Z0-9_]+)$`; any other name starting with `PREFIX` is the malformed fault. Check `TYPE` against `DRIVERS` here, so its value never reaches a message. Convert `READ_ONLY` before calling `parse_driver_config`; prefix a parser error with `QV_CONNECTION_<n>: `. Known fields are `{"name", "type", *DRIVERS[type].config_to_dict(config)}`, as `server/config.py::_connection` does.

- [ ] **Step 5:** Run the test file (pass), `uv run ruff check`, the project's type check, `uv run python scripts/vmodel_check.py --strict`.

- [ ] **Step 6: Commit** `Read connections from QV_CONNECTION_ variables`.

---

### Task 2: Serve them from memory

**Files:**
- Modify: `backend/queryview/env_connections.py`, `connect.py`, `app.py` (`lifespan`), `__main__.py`, `mcp_server.py` (docstrings: `created_by` gains `"env"`)
- Test: `backend/queryview/test_env_connections.py`, `backend/queryview/test_main.py`
- Docs: `docs/specs/connect.md`, `docs/specs/mcp.md`, `docs/user_guide/mcp.md`, `CHANGELOG.md`

**Interfaces:**
- Consumes: Task 1's `read`, `EnvConnection`, `EnvConnectionError`; `connect._session_conns`, `AGENT_CONNS`, `_SessionConn`, `list_connection_names`, `_now_ms`.
- Produces:
  ```python
  # env_connections.py
  async def register(environ: Mapping[str, str]) -> None
  # connect.py
  env_skipped: dict[str, str] = {}   # saved connection name -> "QV_CONNECTION_<n>_NAME"
  ```
  A saved entry of `list_connections_for` carries `"env_skipped": "QV_CONNECTION_<n>_NAME"` when its name is in `env_skipped`; an environment entry has `"scope": "session"`, `"created_by": "env"`.

- [ ] **Step 1: Spec statements** in `docs/specs/connect.md`: `connect, env, startup, no test` (registered without connecting); `connect, env, memory` (process-wide, every session and the agent resolve it, no row written); `connect, env, fixed` (delete, the agent's remove, save, lock and a form connect under its name are refused); `connect, env, clash, skipped` (a saved namesake keeps the name, the environment one is not registered, the skip is logged and the saved card carries `env_skipped`). Update the `created_by` wording on the two MCP pages.

- [ ] **Step 2: Failing tests** (a fixture clears `_session_conns[AGENT_CONNS]` and `env_skipped` after each):

```python
def test_registered_without_connecting():   # host unreachable; register() still lists it
    _run(register(CH))
    [c] = [c for c in _run(list_connections_for(sid)) if c["name"] == "warehouse"]
    assert (c["scope"], c["created_by"], c["locked"]) == ("session", "env", False)
    assert "warehouse" not in _run(list_connection_names())      # nothing saved

def test_cannot_be_deleted():        # delete_connection(sid, "warehouse", "") -> ok False, still listed
def test_agent_cannot_remove():      # mcp_server.remove_connection("warehouse") -> ok False, still listed
def test_cannot_be_saved():          # save_session_connection -> ok False, no row
def test_cannot_be_locked():         # lock_connection -> ok False
def test_form_connect_under_its_name_refused():  # Review Focus 2: no row named "warehouse" afterwards
def test_saved_namesake_wins():      # save "warehouse" first, then register(CH):
    # the one listed entry is scope "saved" with env_skipped == "QV_CONNECTION_0_NAME"
```

The refusal message for delete, remove and save is exactly:
`"warehouse" comes from environment variables; unset them and restart to remove it`

In `test_main.py`: a `.env` holding `CH` with `_0_TYPE=oracle` makes `run([])` exit non-zero with `QV_CONNECTION_0_TYPE: unknown connection type` on stderr, and the server is not started (Review Focus 5).

- [ ] **Step 3:** Run both test files; expect failures.

- [ ] **Step 4: Implement.**
  - `register`: `read`, then per connection either record `env_skipped[name]` and log a warning naming the variable, or put a `_SessionConn(type, config, "env", _now_ms())` under `AGENT_CONNS`.
  - One guard, at the top of `remove_session_connection` and `save_session_connection`, returns the refusal for a `created_by == "env"` entry. `delete_connection` and the agent's `remove_connection` both reach it.
  - Find where the form's connect handles a name held by an agent connection and make sure an `env` one takes the same refusal.
  - `list_connections_for` adds `env_skipped` to saved entries.
  - `lifespan`: `await env_connections.register(os.environ)` after `_ensure_schema()`.
  - `__main__.run`: after `load_dotenv`, call `read(os.environ)` and turn `EnvConnectionError` into `parser.error(str(e))`.

- [ ] **Step 5:** Run the two test files plus `test_connect_flow.py`, `test_mcp_connections.py`, `test_locked_connections.py`; lint, types, `vmodel_check`.

- [ ] **Step 6: Commit** `Serve environment connections from memory`.

---

### Task 3: `queryview export-env`

**Files:**
- Create: `backend/queryview/export_env.py`, `backend/queryview/test_export_env.py`
- Modify: `backend/queryview/connect.py`, `backend/queryview/__main__.py`, `backend/queryview/test_main.py`
- Docs: `docs/specs/connect.md`, `docs/user_guide/creds.md`, `CHANGELOG.md`

**Interfaces:**
- Consumes: `connect.StoredConnection`, `DRIVERS[type].config_to_dict`, Task 1's `read` (round-trip test).
- Produces:
  ```python
  # connect.py
  async def exportable_connections() -> tuple[list[StoredConnection], list[str], list[str]]
  #   (unlocked and readable, locked names, unreadable names), in list_connections() order
  # export_env.py
  def env_lines(conns: list[StoredConnection]) -> list[str]   # QV_CONNECTION_<i>_<FIELD>='value'
  def main(argv: list[str]) -> int                            # argv = [PATH]; the exit code
  ```

- [ ] **Step 1: Spec statements** in `docs/specs/connect.md`: `connect, env, export, file` (the lines, created mode 600, an existing file refused, round-trips through `.env`); `connect, env, export, locked` (locked rows are left out entirely and named on the terminal); `connect, env, export, unreadable`. In `docs/user_guide/creds.md`, one section on the command: run on the server machine, plain-text passwords, locked ones skipped, saved copies remain.

- [ ] **Step 2: Failing tests:**

```python
NASTY = "p'a\"s\\s #$= w\nord"

def test_round_trip(tmp_path):          # Review Focus 1
    # save clickhouse "warehouse" with password NASTY and read_only True, export to tmp_path/"c.env"
    [c] = read(dotenv_values(path))
    assert (c.name, c.type, c.config.password, c.config.read_only) == ("warehouse", "clickhouse", NASTY, True)

def test_file_is_owner_only(tmp_path):  # stat(path).st_mode & 0o777 == 0o600
def test_existing_file_refused(tmp_path):  # main -> 1, file unchanged, stderr "<path> already exists"
def test_locked_left_out(tmp_path, capsys):  # locked "vault": its name nowhere in the file,
    # stdout has "Skipped locked: vault"
def test_unreadable_skipped(tmp_path, capsys):  # Review Focus 3: stdout "Skipped unreadable: <name>"
def test_nothing_to_export(tmp_path, capsys):   # no file created, "No saved connections to export", 0
```

In `test_main.py`: `run(["export-env", str(path)])` writes the file and does not start the server.

- [ ] **Step 3:** Run both test files; expect failures.

- [ ] **Step 4: Implement.**
  - Fields per connection, in order: `NAME`, `TYPE`, then each `config_to_dict` key upper-cased; booleans as `true`/`false`. The picker's remembered database is not exported.
  - Quote so `dotenv_values` returns the value unchanged; the round-trip test decides the escaping.
  - Create with `os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)`.
  - `__main__.run`: when the first argument is `export-env`, `load_dotenv(".env")` then `sys.exit(export_env.main(rest))`, before the server's parser runs.
  - On success print exactly these lines, the middle two only when they apply:
    ```
    Wrote <N> connections to <path>. Passwords are in plain text.
    Skipped locked: <names, comma separated>
    Skipped unreadable: <names, comma separated>
    The saved copies remain: delete them on the Connect page, or each exported name clashes at the next start.
    ```

- [ ] **Step 5:** Run both test files; lint, types, `vmodel_check`.

- [ ] **Step 6: Commit** `Add queryview export-env`.

---

### Task 4: Connect page

**Files:**
- Modify: `frontend/src/app/savedConnections.ts`, `frontend/src/app/controls/AgentBadge.tsx`, `frontend/src/app/ConnectView.tsx`, `e2e/fixtures.ts` (only if the throwaway-backend helper cannot reuse a data folder), `e2e/connections.spec.ts`
- Docs: `docs/user_guide/connect.md` (new section **Environment connections**), `CHANGELOG.md`
- Delete: this plan and its spec (`docs/AGENTS.md`: removed once implemented)

**Interfaces:**
- Consumes: Task 2's card fields `created_by: "env"` and `env_skipped`.
- Produces: `data-testid="conn-env-badge"` (text `env`, title `From environment variables`); `data-testid="conn-env-skipped"` (text `⚠`, title and `aria-label` `<variable> has this name and was skipped; rename or delete one of them and restart`).

- [ ] **Step 1: Guide statements** in `docs/user_guide/connect.md`: the variables with the example block from the spec (`connect, env, variables`); the card shows **env** and has no save, edit, lock or delete (`connect, env, card`); a name clash shows the warning on the saved card (`connect, env, clash`); a link to the export section in `creds.md`.

- [ ] **Step 2: Failing browser tests** in `e2e/connections.spec.ts`, on a throwaway backend started with extra environment (the helper at `e2e/fixtures.ts`, "a throwaway DATA_DIR, with `env(dataDir)` added"), pointing `QV_CONNECTION_0_*` at the seeded DuckDB file:

```ts
// req: connect, env, card
// the card "from_env" shows conn-env-badge, has no save / edit / lock / delete button, and opens

// req: connect, env, clash
// start once, save a connection "dup", stop; start again on the same data folder with
// QV_CONNECTION_0_NAME=dup: one "dup" card, with conn-env-skipped whose title names QV_CONNECTION_0_NAME
```

- [ ] **Step 3: Implement.** `created_by?: 'user' | 'agent' | 'env'` and `env_skipped?: string` on `SavedConnection`; the badge component renders the `env` badge beside the agent case; the card hides save and delete for `created_by === 'env'` (edit and lock are already saved-only: confirm) and renders the warning for `env_skipped`.

- [ ] **Step 4:** `npm run build:e2e`, start the databases with the `claudeai-run` skill, run `npx playwright test e2e/connections.spec.ts --trace off`; frontend lint and types; `vmodel_check`.

- [ ] **Step 5:** Delete `docs/superpowers/plans/2026-12-27-env-connections.md` and `docs/superpowers/specs/2026-12-27-env-connections-design.md`; grep for links to either.

- [ ] **Step 6: Commit** `Show environment connections on the Connect page`, push, and wait for CI to run the full suites.
