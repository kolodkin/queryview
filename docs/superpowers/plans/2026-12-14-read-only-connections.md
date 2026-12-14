# Read-only connections Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A connection-wide **Read-only** setting that makes a Scripts run (and the agent's `run_script`) read-only too, enforced by the database.

**Architecture:** Every driver config gains `read_only: bool = False`, parsed by one helper in `drivers/base.py` and stored in the existing encrypted config blob (no migration). With it on, each driver's `execute_script` hands the script to one shared helper that runs every statement through that driver's `run_sql`. The form sends it as one checkbox.

**Tech Stack:** Python (FastAPI backend, pytest), React + TypeScript (vitest), Playwright e2e.

**Spec:** `docs/superpowers/specs/2026-12-14-read-only-connections-design.md`

## Global Constraints

- Load the project `vmodel` skill before each task; a test names its doc ID (`# req: …`).
- Config key and dataclass field: `read_only`. UI label: **Read-only**. Only JSON `true` turns it on; anything else is `False`.
- Default off: a stored config without the key loads as `read_only=False`.
- No new statement parsing: a read-only script gets `run_sql`'s refusals and nothing else.
- No badge on the pill or card. Docs never call it a security boundary.
- `uv run`, imports at file top, no `__all__`, invented example names only.
- A read-only script keeps the script run's split, row cap (`SCRIPT_ROW_CAP`) and stop at the first failure; it takes `run_sql`'s 60-second limit and one connection per statement.

## Review Focus

Each line's test is in the task named.

1. An edit of a saved read-only connection that leaves the box alone keeps it on (Task 3).
2. `read_only` sent as the string `"true"` or `1` by an agent does not turn it on silently wrong: it is off, as documented (Task 1).
3. A read-only script that only reads still returns rows on every driver (Task 2, each driver's "allowed" half).
4. A statement `run_sql` refuses (Postgres `COPY`, MySQL `INTO OUTFILE`, Neo4j `TERMINATE TRANSACTIONS`) fails that statement and stops the script (Task 2).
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

Task 2 appends what such a script gives up.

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

### Task 2: A read-only script runs through `run_sql`

**Files:**
- Modify: `backend/queryview/drivers/base.py`; the six driver modules' `execute_script`
- Modify: `docs/architecture/overview.md`; `docs/architecture/neo4j.md` ("script" statement: write mode unless the connection is read-only)
- Test: `backend/queryview/drivers/test_base.py`, `test_contract.py`, `test_file_drivers.py`

**Interfaces:**
- Consumes: `config.read_only` (Task 1); `Driver.run_sql`, `run_script`, `SCRIPT_ROW_CAP`.
- Produces, in `base.py`:

```python
async def run_read_only_script(
    driver: Driver, config: DriverConfig, sql: str, database: str | None, dialect: str = ""
) -> list[StatementResult]
```

- [ ] **Step 1: Append the spec's "What a read-only script gives up" list** to the `## Read-only connections` section of `overview.md`.

- [ ] **Step 2: Write the failing tests**, each tagged `# req: architecture/overview/read-only-connection`.

`test_base.py`, with a stub driver whose `run_sql` records its calls and returns `Err("refused")` for a statement holding `COPY`:

```python
def test_a_read_only_script_runs_each_statement_through_run_sql_and_stops_at_a_refusal():
    out = asyncio.run(run_read_only_script(stub, CFG, "SELECT 1; COPY t TO 'f'; SELECT 2", "shop"))
    assert [(r.sql, r.ok, r.message) for r in out] == [("SELECT 1", True, ""), ("COPY t TO 'f'", False, "refused")]
    assert stub.calls == [("SELECT 1", "shop", SCRIPT_ROW_CAP + 1), ("COPY t TO 'f'", "shop", SCRIPT_ROW_CAP + 1)]
    assert out[0].rows is not None
```

`test_contract.py`, over every driver, patching `run_sql` and the driver's own connect so a write path would fail loudly:

```python
@pytest.mark.parametrize("name", sorted(DRIVERS))
def test_execute_script_on_a_read_only_config_uses_run_sql(name, monkeypatch):
    d, sample = DRIVERS[name], SAMPLES[name]
    seen = []
    async def fake_run_sql(config, sql, database, max_rows):
        seen.append(sql)
        return RowsResult(QueryRows([], []))
    monkeypatch.setattr(d, "run_sql", fake_run_sql)
    out = asyncio.run(d.execute_script(replace(sample.config, read_only=True), "SELECT 1; SELECT 2", None))
    assert seen == ["SELECT 1", "SELECT 2"] and [r.ok for r in out] == [True, True]
```

`test_file_drivers.py` (real SQLite and DuckDB files, the `db` fixture):

```python
def test_a_read_only_connection_refuses_a_script_write_and_still_reads(db):
    ro = replace(db.config, read_only=True)
    out = _run(db.driver.execute_script(ro, "SELECT count(*) FROM items; INSERT INTO items VALUES (4,'delta')", None))
    assert [r.ok for r in out] == [True, False] and out[1].message
    assert out[0].rows is not None and out[0].rows.data == [[3]]
    assert db.count("items") == 3
    assert _run(db.driver.execute_script(db.config, "INSERT INTO items VALUES (4,'delta')", None))[0].ok
    assert db.count("items") == 4
```

- [ ] **Step 3: Run them, expect FAIL** (`ImportError: run_read_only_script`, then the insert succeeding)

Run: `uv run --group test pytest backend/queryview/drivers -k "read_only" -v`

- [ ] **Step 4: Implement.** `run_read_only_script` calls `run_script(sql, run_one, dialect)` where `run_one` awaits `driver.run_sql(config, stmt, database, SCRIPT_ROW_CAP + 1)` and maps `Err` to a failed `StatementResult` and `RowsResult` to one with `rows`. Each driver's `execute_script` opens with:

```python
if config.read_only:
    return await run_read_only_script(self, config, sql, database)
```

passing `dialect="mysql"` and `dialect="neo4j"` in those two drivers, as their write paths do. Nothing else in the drivers changes.

- [ ] **Step 5: Run the backend suite, expect PASS**

Run: `uv run --group test pytest backend/queryview scripts -q`

- [ ] **Step 6: Commit** — `Scripts: a read-only connection runs them through run_sql`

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

Follow with the caveats as prose: it guards against slips and is no substitute for a read-only login; each statement then runs on its own connection for at most 60 seconds, so `SET`, `BEGIN` and temporary tables do not carry; and what the agent's `run_sql` refuses is refused (link `../architecture/mcp.md`). `scripts.md` gets one line under its one-connection statement linking here.

- [ ] **Step 2: Write the failing tests.**

`e2e/scripts.spec.ts`, for `DUCK` and `caseById("postgres")`:

```ts
// req: user_guide/connect/read-only
test(`a read-only connection refuses a script write [${c.id}]`, …)
```

Connect as `connect()` does but tick `conn-read-only` before the Connect click (give `connect` an optional `readOnly` argument in `e2e/fixtures.ts`). Run `SELECT 1; CREATE TABLE <uniqueTable> (id INT)`; expect `scripts-status` to show the failure and `dbExec`/a query to find no such table. Then run `SELECT count(*) FROM items` and expect `3` in `scripts-output`.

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

Expected: all pass, the check exits 0. The Postgres e2e case is what proves the path against a real server.

- [ ] **Step 6: Run the `devpowers:shortify` checklist** on the touched doc pages.

- [ ] **Step 7: Commit** — `Connections: a Read-only setting on the form, for scripts and the agent`, deleting `docs/superpowers/plans/2026-12-14-read-only-connections.md` and `docs/superpowers/specs/2026-12-14-read-only-connections-design.md` in it.
