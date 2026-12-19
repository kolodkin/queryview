# Postgres Rows as a Graph Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On a Postgres connection, an Explorer table page shows its rows as nodes and draws the rows linked to a picked row by foreign keys.

**Architecture:** The Postgres driver reads the key catalog, reports each table's primary key in the table list, and answers a new `around` call with the same `n, r, m` rows the Explorer's Cypher returns. The Explorer turns the page's rows into nodes with the key, and feeds the existing graph panel; the drawing code is unchanged.

**Tech Stack:** Python 3.11, FastAPI, asyncpg, pytest; React, TypeScript, vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-19-postgres-row-graph-design.md`. Read it first; this plan argues from it.

## Global Constraints

- Postgres only, Explorer only, `public` schema only.
- Three views, **Table**, **Graph**, **Side by side**; a Postgres table page opens on **Table**. Neo4j pages keep opening **Side by side**.
- Up to 300 relationships per pick; at 300 the existing "there may be more" note shows.
- A node: `{"id", "labels": [table], "properties": {column: value}}`. A relationship: `{"id", "type": constraint name, "start": referencing node id, "end": referenced node id, "properties": {}}`.
- Node id: compact JSON array of the table name and the key values as text, in key order: `["orders","42"]`. Python `json.dumps(..., separators=(",", ":"), ensure_ascii=False)` and JS `JSON.stringify` must give the same string.
- A **usable key** is a primary key whose columns are all `int2`, `int4`, `int8`, `text`, `varchar` or `uuid`: types whose `::text` equals what the browser shows. A table without one (no key, another type, a view) keeps the table-only page and is never a node.
- Every statement runs in a read-only transaction under the connection's query timeout. Identifiers are quoted; key values are bound parameters.
- Repo rules: `uv run`, imports at file top, no `__all__`, invented example names only, no AI attribution in commits. Load the project `vmodel` skill before adding a test and before editing docs; end doc edits with `devpowers:shortify`.

## Review Focus

1. **Composite primary and foreign keys**: every column is matched, and the id carries every key value in order. Tests in Tasks 1 and 3.
2. **A self-referencing foreign key** (`staff.manager_id -> staff.id`): the row's manager and its reports are both drawn, each relationship once. Test in Task 1.
3. **A table or column name that needs quoting** (`Order Items`, a name holding `"`): the SQL quotes it, never splices it raw. Test in Task 1.
4. **An id the server cannot use** (not JSON, wrong number of key values, a table without a usable key, a row deleted since the page loaded): `ok: false` with a message, and no fetch SQL for the first three. Tests in Tasks 1 and 2.
5. **A NULL foreign key column**: the row is drawn alone, with no relationship and no error. Test in Task 4 (e2e, real Postgres).

---

### Task 1: Driver — keys in the table list, and `around`

**Files:**
- Modify: `backend/queryview/drivers/postgres.py`
- Modify: `backend/queryview/drivers/base.py` (comment on `TablesResult.tables`: optional `"key": [column, ...]`)
- Modify: `docs/architecture/api.md` (the statement and ID, see Step 1)
- Test: `backend/queryview/drivers/test_postgres.py`

**Interfaces:**
- Produces: `list_tables` entries gain `"key": list[str]` when the table has a usable key (absent otherwise).
- Produces: `async def around(self, config: PgConfig, database: str | None, node_id: str, limit: int) -> RowsResult | Err` on `PostgresDriver`. Not added to the `Driver` protocol: callers use `getattr`.
- Result: `meta = [Column("n","Node"), Column("r","Relationship"), Column("m","Node")]`; one row per relationship, `n` the picked row; a row with no relationships gives one row `[n, None, None]`.
- Errors (`Err.message`): `"invalid node id"` (not a JSON array of strings, or fewer than two items), `"no such table or key"` (table not in `public` with a usable key, or wrong number of values), `"row not found"`.

- [ ] **Step 1: State it.** In `docs/architecture/api.md`, add the route row `POST /api/db/around` (body `{id, limit}`, reply `{ok, meta, data}`) and `key` to the `/api/db/tables` row. Below the table, add a short section "Rows as a graph (Postgres)" under `<!-- req: around -->` stating the node and relationship shape, the id, the usable-key rule and the three error messages from Global Constraints and Interfaces, linking up to the guide section Task 4 adds. Copy the marker form of the nearest ID'd statement on the page.

- [ ] **Step 2: Write the failing tests** in `test_postgres.py`, under `# req: architecture/api/around`, reusing the file's fake-connection pattern (a `_Conn` whose `fetch(sql, *args)` records calls and returns canned records by matching on `pg_constraint` vs the generated SQL):

```python
def test_list_tables_reports_usable_keys(monkeypatch):
    # catalog: orders(id int8), order_lines(order_id int8, line_no int4), events(at timestamptz), notes: no key
    tables = {t["name"]: t for t in _run(d.list_tables(cfg, "shop")).tables}
    assert tables["orders"]["key"] == ["id"]
    assert tables["order_lines"]["key"] == ["order_id", "line_no"]
    assert "key" not in tables["events"] and "key" not in tables["notes"]

def test_around_returns_the_row_and_both_sides(monkeypatch):
    # orders.customer_id -> customers.id (orders_customer_fkey); order_lines.order_id -> orders.id (lines_order_fkey)
    r = _run(d.around(cfg, "shop", '["orders","42"]', 300))
    assert [c.type for c in r.rows.meta] == ["Node", "Relationship", "Node"]
    n, out, m = r.rows.data[0]
    assert n == {"id": '["orders","42"]', "labels": ["orders"], "properties": {"id": 42, "customer_id": 7}}
    assert out == {"id": '["orders_customer_fkey",["orders","42"],["customers","7"]]', "type": "orders_customer_fkey",
                   "start": '["orders","42"]', "end": '["customers","7"]', "properties": {}}
    assert m["id"] == '["customers","7"]' and m["labels"] == ["customers"]
    _, incoming, line = r.rows.data[1]
    assert incoming["start"] == '["order_lines","42","1"]' and incoming["end"] == '["orders","42"]'
    assert captured["readonly"] is True and 300 in captured["args"]
    assert "42" in captured["args"] and "42" not in captured["sql"]  # bound, never spliced

def test_around_a_row_with_no_relationships_is_one_row_of_nulls(monkeypatch): ...   # data == [[n, None, None]]
def test_around_self_reference_draws_manager_and_reports_once(monkeypatch): ...     # staff_manager_fkey: 2 rows, distinct relationship ids
def test_around_quotes_identifiers(monkeypatch): ...  # table 'Order "Items"' -> '"Order ""Items"""' in sql
def test_around_skips_a_neighbour_table_without_a_usable_key(monkeypatch): ...      # no SELECT names that table
@pytest.mark.parametrize("node_id, message", [
    ("nope", "invalid node id"), ('["orders"]', "invalid node id"), ('{"a":1}', "invalid node id"),
    ('["orders","1","2"]', "no such table or key"), ('["notes","1"]', "no such table or key"),
])
def test_around_rejects_an_unusable_id(monkeypatch, node_id, message): ...  # Err(message); only catalog SQL ran
def test_around_a_deleted_row_is_row_not_found(monkeypatch): ...            # Err("row not found")
```

- [ ] **Step 3: Run them, expect failure.** `uv run --group test pytest backend/queryview/drivers/test_postgres.py -k "around or usable_keys"` — FAIL (`around` missing, no `key`).

- [ ] **Step 4: Implement.**
  - `async def _keys(conn) -> tuple[dict[str, list[tuple[str, str]]], list[_Fk]]`: two `pg_constraint` reads limited to `public`. Primary keys as `{table: [(column, format_type(atttypid, atttypmod))]}`, keeping only usable keys (filter on `pg_type.typname`); foreign keys as `_Fk(name, child, child_cols, parent, parent_cols)` (a `NamedTuple`), columns in constraint order via `unnest(conkey, confkey) WITH ORDINALITY`.
  - `list_tables`: call `_keys` on the same connection and add `"key"` to each table that has one.
  - `around`: parse and check the id; one connection, one `transaction(readonly=True)`; fetch the picked row (`to_jsonb(t)`), then one statement that is a `UNION ALL` of one `SELECT` per foreign key touching the table (as child: join to the parent; as parent: join to the child), each returning the constraint name, a direction flag, `to_jsonb(o)` and `ARRAY[o."k"::text, ...]` (the other row's key, so ids come from Postgres text), ending `LIMIT $n`. Skip a foreign key whose other table has no usable key. The picked row is matched with `t."k" = $i::text::<format_type>`.
  - Quote identifiers the way `select_all_sql` in `base.py` does; decode json with the module's existing `parse_json_text`/`to_json_value`.
  - Module docstring: one paragraph on `_keys` and the `UNION ALL`, and `# shortcut: keys of int, text, varchar or uuid columns only; widen when a text form the browser can reproduce exists for other types`.

- [ ] **Step 5: Run them, expect pass.** Same command — PASS. Then `uv run --group test pytest backend/queryview/drivers`.

- [ ] **Step 6: Commit** `postgres.py`, `base.py`, `test_postgres.py`, `api.md`: "Postgres driver: table keys and a row's neighbourhood".

### Task 2: API — `POST /api/db/around`

**Files:**
- Modify: `backend/queryview/connect.py`, `backend/queryview/app.py`
- Test: `backend/queryview/test_api_db.py`

**Interfaces:**
- Consumes: `PostgresDriver.around` (Task 1).
- Produces: `async def around(sid: str, node_id: str, limit: int) -> dict[str, Any]` in `connect.py`, next to `run_query`, replying through `_rows_reply`; a driver without `around` gives `{"ok": False, "message": "this connection has no row graph"}`.
- Produces: `POST /api/db/around`, body `{"id": str, "limit": int}`; `limit` clamped to 1..300, default 300. A missing or non-string `id` is `400 {"ok": false, "message": "id required"}`; gate errors as `/api/db/query` (`_gate_error(r, ("no-session",))`). Reply `{ok, meta, data}`.

- [ ] **Step 1: Write the failing tests** in `test_api_db.py`, under `# req: architecture/api/around`, following `test_requests_run_within_the_session_query_timeout` (a DuckDB session connection, `monkeypatch.setattr(driver, "around", fake, raising=False)`):

```python
def test_around_passes_the_id_and_a_clamped_limit(monkeypatch, tmp_path):
    # fake returns RowsResult(QueryRows([Column("n","Node"),Column("r","Relationship"),Column("m","Node")], [[{"id":"x"},None,None]]))
    r = c.post("/api/db/around", json={"id": '["orders","42"]', "limit": 5000}).json()
    assert r["ok"] is True and [m["type"] for m in r["meta"]] == ["Node", "Relationship", "Node"]
    assert seen == [('["orders","42"]', 300)]
    c.post("/api/db/around", json={"id": '["orders","42"]'}); assert seen[-1][1] == 300

def test_around_needs_an_id_and_a_driver_that_has_it(tmp_path):
    assert c.post("/api/db/around", json={}).status_code == 400
    r = c.post("/api/db/around", json={"id": '["t","1"]'}).json()   # DuckDB: no around
    assert r == {"ok": False, "message": "this connection has no row graph"}
```

  Add `("POST", "/api/db/around", {"id": "x"})` to the file's existing no-session parametrized list.

- [ ] **Step 2: Run, expect failure.** `uv run --group test pytest backend/queryview/test_api_db.py -k around` — FAIL with 404/405.
- [ ] **Step 3: Implement** the `connect.py` function and the route as specified.
- [ ] **Step 4: Run, expect pass**, then the whole file.
- [ ] **Step 5: Commit**: "API: POST /api/db/around".

### Task 3: Frontend core — rows as nodes, and the panel's table slot

**Files:**
- Modify: `frontend/src/core/graph/graphData.ts`, `frontend/src/core/graph/GraphResult.tsx`
- Test: `frontend/src/core/graph/graphData.test.ts`

**Interfaces:**
- Produces: `export function rowsGraph(rows: QueryRows, table: string, key: string[]): Graph | null` — one node per row, in row order: `id = JSON.stringify([table, ...key.map((k) => String(cell))])`, `labels: [table]`, `properties` = every column by name; `edges: []`, `labels: [table]`. `null` when `key` is empty or a key column is not in `rows.meta`.
- Produces: `GraphPanel` gains three optional props, all unused by today's callers:
  - `graph?: Graph | null` — the page's graph, used instead of `extractGraph(rows)`;
  - `opens?: GraphMode` — the opening view, default `'both'`;
  - `table?: (pick: { picked: string | null; onPick: (id: string) => void }) => ReactNode` — drawn in place of the node and relationship tables, in the **Table** and **Side by side** views.
  `GraphResult` takes the same `table` prop and calls it with its existing `pickedId` and `pickRow`.

- [ ] **Step 1: Write the failing tests** in `graphData.test.ts` (keep the file's existing ID marker; this is unit logic):

```ts
const page = { meta: [{ name: 'order_id', type: 'int8' }, { name: 'line_no', type: 'int4' }, { name: 'sku', type: 'text' }],
               data: [[42, 1, 'A-1'], [42, 2, 'B-7']] } as QueryRows
it('makes a node of each row, identified by table and key', () => {
  const g = rowsGraph(page, 'order_lines', ['order_id', 'line_no'])!
  expect(g.nodes.map((n) => n.id)).toEqual(['["order_lines","42","1"]', '["order_lines","42","2"]'])
  expect(g.nodes[0]).toMatchObject({ labels: ['order_lines'], properties: { order_id: 42, line_no: 1, sku: 'A-1' } })
  expect(g.edges).toEqual([]); expect(g.labels).toEqual(['order_lines'])
})
it('is null without a key, or when the page lacks a key column', () => {
  expect(rowsGraph(page, 'order_lines', [])).toBeNull()
  expect(rowsGraph(page, 'order_lines', ['id'])).toBeNull()
})
```

- [ ] **Step 2: Run, expect failure.** `npm test -w frontend -- graphData` — FAIL (`rowsGraph` not exported).
- [ ] **Step 3: Implement** `rowsGraph`, then the three props. Where `GraphResult` renders its node and relationship tables, render `table({ picked: pickedId, onPick: pickRow })` when given. Update the leading comments of both modules.
- [ ] **Step 4: Run, expect pass**; then `npm test -w frontend` and `npm run lint -w frontend`.
- [ ] **Step 5: Commit**: "Graph panel: rows as nodes, an opening view and a table slot".

### Task 4: Explorer — the Postgres table page, guide and e2e

**Files:**
- Modify: `frontend/src/app/ExplorerView.tsx`
- Modify: `docs/user_guide/explorer.md`, `docs/user_guide/graph.md`
- Test: `e2e/explorer.spec.ts`

**Interfaces:**
- Consumes: `rowsGraph`, `GraphPanel`'s `graph`/`opens`/`table` (Task 3); `/api/db/around`, `tables[].key` (Tasks 1–2).

- [ ] **Step 1: State it.** `explorer.md`: a section "Postgres rows as a graph" under `<!-- req: postgres-graph -->`, written from the spec's "What the user sees" as finally approved (three views, opens on **Table**, pick a row, click a node, label, caption, relationship type and direction, table-only for a table without a usable key, public schema, an unindexed incoming foreign key is slow), linking to `graph.md#a-nodes-neighbourhood` for what both share. `graph.md`: its opening paragraph and "A node's neighbourhood" say a Postgres table page works the same, link back; do not repeat the rules.

- [ ] **Step 2: Write the failing e2e test** in `explorer.spec.ts`, under `// req: user_guide/explorer/postgres-graph`. Seed in the worker's database with `dbExec("postgres", await seeds.pgDb(), ...)`:

```sql
DROP TABLE IF EXISTS qv_books, qv_authors, qv_notes;
CREATE TABLE qv_authors (id int PRIMARY KEY, name text);
CREATE TABLE qv_books (id int PRIMARY KEY, title text, author_id int CONSTRAINT qv_books_author_fkey REFERENCES qv_authors(id));
CREATE TABLE qv_notes (body text);
INSERT INTO qv_authors VALUES (1, 'Ada'), (2, 'Ben');
INSERT INTO qv_books VALUES (10, 'Tides', 1), (11, 'Salt', 1), (12, 'Orphan', NULL);
INSERT INTO qv_notes VALUES ('no key');
```

  Connect with the file's Postgres `connect(...)` helper, open the Explorer, then assert, using `e2e/neo4j.spec.ts` "the Explorer draws a picked node's neighbourhood" as the model for locators:
  - `qv_authors`: `qv-view-table` is pressed; `explorer-output` is visible; no `qv-graph`.
  - Click the `Ada` row, then `qv-view-both`: `qv-graph` has `data-nodes="3"`, `data-edges="2"`; `qv-details` contains `Ada`; `explorer-output` is still the table (left of the graph).
  - `qv_books`, pick `Orphan`, `qv-view-graph`: `data-nodes="1"`, `data-edges="0"`, no `qv-around-error` (Review Focus 5).
  - `qv_books`, pick `Tides`: 2 nodes, 1 edge; the relationship's details show `qv_books_author_fkey`.
  - `qv_notes`: no `qv-view-table` toggle; `explorer-output` visible.
  - The **Fields** picker still hides a column on `qv_authors`.

- [ ] **Step 3: Run, expect failure.** Start services with the `claudeai-run` skill, `npm run build:e2e`, then `npx playwright test e2e/explorer.spec.ts -g "Postgres" --trace off` — FAIL (no toggle).

- [ ] **Step 4: Implement** in `ExplorerView.tsx`:
  - `TableInfo` gains `key?: string[]`.
  - `const pageGraph = useMemo(...)`: `rowsGraph(result, selected.name, selected.key)` when the connection is Postgres, the table has `key` and `result` is set; else `undefined`.
  - `useAround(page, sql: boolean)`: when `sql`, post `/api/db/around` `{ id, limit: AROUND_LIMIT }` in place of the Cypher `/api/db/query` body; the reply handling stays shared.
  - `GraphPanel`: pass `graph={pageGraph}`, `opens={pageGraph ? 'table' : 'both'}` and, when `pageGraph`, `table={({ picked, onPick }) => <ResultsTable ... testid="explorer-output" selectedRow={ids.indexOf(picked)} onRowClick={(i) => onPick(ids[i])} />}` with `ids = pageGraph.nodes.map((n) => n.id)`, keeping `columns`, `rows`, `types`, `shownIdx`, `dimmed`.
  - Update the component's leading comment.

- [ ] **Step 5: Run, expect pass**, then go up: `uv run --group test pytest backend/queryview scripts`, `npm test -w frontend`, `npm run lint -w frontend`, `npx playwright test e2e/explorer.spec.ts e2e/neo4j.spec.ts e2e/acceptance.spec.ts --trace off`, `uv run python scripts/vmodel_check.py --strict`.

- [ ] **Step 6: Finish the docs.** Run the `devpowers:shortify` checklist on `explorer.md`, `graph.md`, `api.md`. Delete `docs/superpowers/specs/2026-12-19-postgres-row-graph-design.md` and this plan (`docs/AGENTS.md`), fixing any link to them.

- [ ] **Step 7: Commit**: "Explorer: Postgres rows as a graph".
