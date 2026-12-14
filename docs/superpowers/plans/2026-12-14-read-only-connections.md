# Read-only connections Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A connection-wide **Read-only** setting that makes a Scripts run (and the agent's `run_script`) read-only too, enforced by the database.

**Architecture:** Every driver config gains `read_only: bool = False`, parsed by one helper in `drivers/base.py` and stored in the existing encrypted config blob (no migration). Each driver's `execute_script` reads it and opens its run the way its read paths already do. The form sends it as one checkbox.

**Tech Stack:** Python (FastAPI backend, pytest), React + TypeScript (vitest), Playwright e2e.

**Spec:** `docs/superpowers/specs/2026-12-14-read-only-connections-design.md`

## Global Constraints

- Load the project `vmodel` skill before each task; a test names its doc ID (`# req: …`).
- Config key and dataclass field: `read_only`. UI label: **Read-only**. Only JSON `true` turns it on; anything else is `False`.
- Default off: a stored config without the key loads as `read_only=False`.
- No statement parsing in QueryView; the database's own error is the statement's error.
- No badge on the pill or card. Docs never call it a security boundary.
- `uv run`, imports at file top, no `__all__`, invented example names only.
- Per-database mechanism, verbatim from the spec:
  - Neo4j: read access mode. ClickHouse: `readonly=2`.
  - DuckDB file: opened `read_only`. DuckDB `:memory:`: unchanged. DuckDB folder: run refused.
  - SQLite: `mode=ro`, `ATTACH` refused.
  - Postgres: `SET default_transaction_read_only = on`. MySQL: `SET SESSION TRANSACTION READ ONLY`.

## Review Focus

Each line's test is in the task named.

1. An edit of a saved read-only connection that leaves the box alone keeps it on (Task 3).
2. `read_only` sent as the string `"true"` or `1` by an agent does not turn it on silently wrong: it is off, as documented (Task 1).
3. A read-only script that only reads still returns rows on every driver (Task 2, each driver's "allowed" half).
4. A DuckDB folder connection with the setting on reports one clear failure, not a partial run (Task 2).
5. A connection saved before this change still runs writing scripts (Task 1, the dropped-key round trip).

---

### Task 1: `read_only` on every driver config

**Files:**
- Modify: `backend/queryview/drivers/base.py`, `clickhouse.py`, `postgres.py`, `mysql.py`, `neo4j.py`, `duckdb.py`, `sqlite.py` (all in `backend/queryview/drivers/`)
- Modify: `docs/architecture/overview.md`
- Test: `backend/queryview/drivers/test_contract.py`

**Interfaces:**
- Produces: `parse_read_only(body: Any) -> bool` in `base.py`; field `read_only: bool = False`, last, on `ChConfig`, `PgConfig`, `MySqlConfig`, `Neo4jConfig`, `DuckConfig`, `SqliteConfig`. `parse_host_port_config` returns it in its fields dict.

- [ ] **Step 1: State it in `docs/architecture/overview.md`**, in a new `## Read-only connections` section before `## Related docs`:

```markdown
<!-- req: read-only-connection -->
Every driver config carries `read_only`, off unless the body sends JSON
`true`. With it on, the driver's script run asks the database to refuse
writes; every other driver method is read-only already.
```

Task 2 appends the per-database table from the spec to this section.

- [ ] **Step 2: Write the failing test** in `test_contract.py`, parameterized over `DRIVERS` like its neighbors:

```python
# req: architecture/overview/read-only-connection
@pytest.mark.parametrize("name", sorted(DRIVERS))
def test_read_only_parses_only_from_true_and_round_trips(name):
    d, sample = DRIVERS[name], SAMPLES[name]
    assert sample.config.read_only is False
    for raw in ("true", 1, None):
        parsed, _ = d.parse_config({**sample.valid_body, "read_only": raw})
        assert parsed.read_only is False
    on, _ = d.parse_config({**sample.valid_body, "read_only": True})
    assert on.read_only is True
    assert d.config_from_dict(d.config_to_dict(on)) == on
    stored = d.config_to_dict(sample.config)
    del stored["read_only"]  # a connection saved before the setting existed
    assert d.config_from_dict(stored).read_only is False
```

- [ ] **Step 3: Run it, expect FAIL** (`AttributeError: … no attribute 'read_only'`)

Run: `uv run --group test pytest backend/queryview/drivers/test_contract.py -k read_only -v`

- [ ] **Step 4: Implement.** `parse_read_only` returns `isinstance(body, dict) and body.get("read_only") is True`. `parse_host_port_config` adds `"read_only": parse_read_only(body)` to its dict; `parse_duck_config` and `parse_sqlite_config` pass it to their config.

- [ ] **Step 5: Run the drivers suite, expect PASS**

Run: `uv run --group test pytest backend/queryview/drivers -q`

- [ ] **Step 6: Commit** — `Drivers: read_only on every connection config`

### Task 2: Script runs honor `read_only`

**Files:**
- Modify: the six driver modules' `execute_script`; `docs/architecture/overview.md`; `docs/architecture/neo4j.md` ("script" statement: write mode unless the connection is read-only)
- Test: `backend/queryview/drivers/test_file_drivers.py`, `test_duckdb.py`, `test_clickhouse.py`, `test_postgres.py`, `test_mysql.py`, `test_neo4j.py`

**Interfaces:**
- Consumes: `config.read_only` (Task 1).
- Produces: no new names. DuckDB folder refusal message, exact: `Read-only connection: a DuckDB folder cannot run scripts`.

- [ ] **Step 1: Append the spec's "How, per database" table** to the `## Read-only connections` section of `overview.md`.

- [ ] **Step 2: Write the failing tests**, each tagged `# req: architecture/overview/read-only-connection`, reusing each file's existing fake:

`test_file_drivers.py` (real SQLite and DuckDB files, the `db` fixture):

```python
def test_a_read_only_connection_refuses_a_script_write_and_still_reads(db):
    ro = replace(db.config, read_only=True)
    out = _run(db.driver.execute_script(ro, "SELECT count(*) FROM items; INSERT INTO items VALUES (4,'delta')", None))
    assert [r.ok for r in out] == [True, False] and out[1].message
    assert db.count("items") == 3
    assert _run(db.driver.execute_script(ro, "ATTACH 'other.db' AS o", None))[0].ok is False
    assert _run(db.driver.execute_script(db.config, "INSERT INTO items VALUES (4,'delta')", None))[0].ok
    assert db.count("items") == 4
```

`test_duckdb.py`:

```python
def test_a_read_only_folder_connection_refuses_the_whole_script(tmp_path):
    out = _run(DuckDBDriver().execute_script(DuckConfig(str(tmp_path), read_only=True), "SELECT 1; SELECT 2", "."))
    assert [(r.ok, r.message) for r in out] == [(False, "Read-only connection: a DuckDB folder cannot run scripts")]

def test_read_only_leaves_an_in_memory_script_alone():
    out = _run(DuckDBDriver().execute_script(DuckConfig(":memory:", read_only=True), "CREATE TABLE t (id INT)", None))
    assert out[0].ok
```

`test_clickhouse.py` (the `fake_ch_fetch` pattern of `test_execute_script_posts_each_statement_as_written`): with `replace(CFG, read_only=True)` every call's `settings["readonly"] == "2"` and `write` stays `True`; with `CFG`, `"readonly" not in settings`.

`test_postgres.py` (`_fake_pg`): with `read_only=True`, `captured["statements"] == ["SET default_transaction_read_only = on", "SELECT 1"]` and one result comes back for the one-statement script; without it, `["SELECT 1"]`.

`test_mysql.py` (`_fake`): with `read_only=True`, `log["sql"] == ["SET SESSION TRANSACTION READ ONLY", "SELECT 1"]`, one result; without it, `["SELECT 1"]`.

`test_neo4j.py` (`fake_bolt`): with `replace(CFG, read_only=True)` the logged mode of every run is `neo4j.READ_ACCESS`; the existing write-mode test stays as the "off" half.

- [ ] **Step 3: Run them, expect FAIL** (the insert succeeds, settings lack `readonly`, …)

Run: `uv run --group test pytest backend/queryview/drivers -k "read_only" -v`

- [ ] **Step 4: Implement, one line or branch per driver:**
  - `neo4j.py`: `_session(config, database, write=not config.read_only)`.
  - `sqlite.py`: `_connect(config, SCRIPT_TIMEOUT_SECONDS, read_only=config.read_only)`.
  - `duckdb.py`: return the folder refusal before opening when `config.read_only and _is_folder(config.path)`; else `_open(config.path, database, config.read_only)` (`_open` already ignores the flag for `:memory:`).
  - `clickhouse.py`: add `"readonly": "2"` to the run's `settings` when on.
  - `postgres.py`: `await conn.execute("SET default_transaction_read_only = on")` before `run_script`, inside the existing `try`.
  - `mysql.py`: `await _fetch(conn, _READ_ONLY, None, query_timeout.get())` before `run_script`, inside the existing `try`.
  - Update each `execute_script` comment that says the run always writes.

- [ ] **Step 5: Run the backend suite, expect PASS**

Run: `uv run --group test pytest backend/queryview scripts -q`

- [ ] **Step 6: Commit** — `Scripts: a read-only connection runs them read-only`

### Task 3: The checkbox, the agent's `config`, the guide

**Files:**
- Modify: `frontend/src/app/ConnectView.tsx` (`ConnectionForm`)
- Modify: `backend/queryview/mcp_server.py` (`add_connection` docstring only: `config` takes an optional `read_only: true`)
- Modify: `docs/user_guide/connect.md`, `docs/user_guide/scripts.md`, `docs/architecture/mcp.md` (`connections` and `run-script` lines), `docs/architecture/api.md` if it lists connection config fields
- Delete: this plan and its spec, in the last commit (`docs/AGENTS.md`)
- Test: `e2e/scripts.spec.ts`, `e2e/connections.spec.ts`, `backend/queryview/test_mcp_connections.py`

**Interfaces:**
- Consumes: the `read_only` body key (Task 1). `fetchSavedConfig` already returns it in `values` as the string `'true'` or `'false'`.
- Produces: checkbox `data-testid="conn-read-only"`, shown for every driver, new and edit forms, above **Session only**.

- [ ] **Step 1: Write the guide.** `connect.md`, new section `## Read-only connections` before `## Related docs`:

```markdown
<!-- req: read-only -->
You can mark a connection **Read-only**, so that a script run on it cannot
write.

- The connection form of every driver has a **Read-only** checkbox, off by
  default and saved with the connection.
- With it on, a [Scripts](./scripts.md) run, the agent's included, is
  refused its writes by the database, whose own error shows on the statement.
```

Follow with the caveats as prose: it guards against slips and is no substitute for a read-only login; a Postgres or MySQL script can switch it off with a `SET`; a DuckDB folder runs no scripts while it is on; [file writes](./scripts.md#file-writes) the server allows stay possible. `scripts.md` gets one line in its per-driver list linking here.

- [ ] **Step 2: Write the failing tests.**

`e2e/scripts.spec.ts`, for `DUCK` and `caseById("postgres")`:

```ts
// req: user_guide/connect/read-only
test(`a read-only connection refuses a script write [${c.id}]`, …)
```

Connect as `connect()` does but tick `conn-read-only` before the Connect click (give `connect` an optional `readOnly` argument in `e2e/fixtures.ts`). Run `CREATE TABLE <uniqueTable> (id INT)`; expect `scripts-status` to show the failure and `dbExec`/a query to find no such table. Then run `SELECT count(*) FROM items` and expect `3` in `scripts-output`.

`e2e/connections.spec.ts`, same req: save a DuckDB connection with the box ticked, open its edit form, expect `conn-read-only` checked; untick, save, reopen, expect unchecked.

`test_mcp_connections.py`, `# req: architecture/mcp/connections`: `add_connection(..., config={…, "read_only": True})` then `run_script` of an `INSERT` on it returns `ok: False` for that statement — reuse the file's existing fake driver or connection fixture, asserting the config the driver received has `read_only is True`.

- [ ] **Step 3: Run them, expect FAIL** (no `conn-read-only` element)

Run: `npm run build:e2e && npx playwright test e2e/scripts.spec.ts e2e/connections.spec.ts -g "read-only" --trace off`

- [ ] **Step 4: Implement the checkbox.** In `ConnectionForm`: `const [readOnly, setReadOnly] = useState(editing?.read_only === 'true')`; `body()` adds `read_only: readOnly`; render a checkbox labelled `Read-only` in the style of `conn-session-only`, not gated on `!editing`.

- [ ] **Step 5: Go up the V** (project `vmodel` skill, "Go up"):

```bash
uv run --group test pytest backend/queryview scripts
npm test -w frontend
npx playwright test e2e/scripts.spec.ts e2e/connections.spec.ts e2e/acceptance.spec.ts --trace off
uv run python scripts/vmodel_check.py --strict
```

Expected: all pass, the check exits 0. The Postgres e2e case is what proves `SET default_transaction_read_only` against a real server; add a `clickhouse` case to the same loop if `readonly=2` has not been seen working by then.

- [ ] **Step 6: Run the `devpowers:shortify` checklist** on the touched doc pages.

- [ ] **Step 7: Commit** — `Connections: a Read-only setting on the form, for scripts and the agent`, deleting `docs/superpowers/plans/2026-12-14-read-only-connections.md` and `docs/superpowers/specs/2026-12-14-read-only-connections-design.md` in it.
