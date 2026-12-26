---
name: vmodel
description: Use when a change alters behavior in this repo, before writing its doc, test or code; when adding, changing or running a test (backend pytest, frontend vitest or Playwright e2e); and when adding or editing a page under docs/.
---

# V-model

Extends the `devpowers:vmodel` skill: load it first for the method (tagged
statements, which of them get a test, the steps down and up the V, where a
decision goes). This skill holds only what is particular to QueryView. When a
`docs/superpowers/` plan splits the work into tasks, each task follows both.

| Doc layer | Doc of record | Test layer | Proved in |
|---|---|---|---|
| Requirements: the user guide | `docs/user_guide/` | Acceptance | any `e2e/*.spec.ts`, by convention `e2e/<feature>.spec.ts` |
| Spec: architecture and design together | `docs/spec/` | System and integration | `backend/queryview/**/test_*.py`, `frontend/src/**/*.test.ts(x)` naming a spec statement |
| Implementation | the module's docstring (Python) or leading comment (TypeScript) | Unit | the test file beside the module, named after it, naming no statement |

The docs root is `docs/`. A statement carries its tags in a hidden marker,
at its end by convention. `docs/user_guide/hooks.md` marks one `<!-- req: hooks, schedule -->`,
`docs/spec/hooks.md` marks one `<!-- req: hooks, schedule, tick -->` below it, and
a test names the second with its tags as written, `# req: hooks, schedule, tick` (`//` in TypeScript), one statement a line.
`e2e/acceptance.spec.ts` holds one journey per user goal a guide page opens with.

## Docs layout

QueryView has a published user guide, so its docs are two folders:

- `docs/user_guide/` holds the requirements: what a user sees and does. It is
  published from `README.md`, so a spec never joins a guide page.
- `docs/spec/` holds the spec: architecture (the rule) and design (the mechanism)
  together, one page per topic. It is what `devpowers:vmodel` calls
  `docs/architecture/`. A topic has the same page name in both folders
  (`user_guide/hooks.md`, `spec/hooks.md`).
- `spec/overview.md`, `spec/api.md` and `spec/storage.md` are the project scope, and
  a driver with rules of its own has a page.
- No module keeps docs beside its source: the backend is one package.

A browser test proves no spec statement, and a backend or frontend test
proves no guide statement. A guide statement with others below it is proved by
theirs; one with none below it needs a browser test.

## Steps

- **Entry layer.** A contract between components here is an API route, an MCP
  tool, a store or a driver. Example: raising the maximum query timeout enters
  at user (`docs/user_guide/queryview.md`, "Query timeout"); the bound check
  inside the module that applies it is unit. On a guide page, state
  what a user can see.
- **Go up.** The suites are independent, so run them side by side:
  - the touched unit and integration test files first, as a quick check;
  - `uv run --group test pytest backend/queryview scripts` and
    `npm test -w frontend`;
  - the touched `e2e/<feature>.spec.ts` and `e2e/acceptance.spec.ts`, also
    when untouched;
  - `uv run python scripts/vmodel_check.py --strict` (also the pre-commit
    hook). It must exit 0: a page with no statement or a test file naming none fails
    like an error.
- **A failure that starts lower** than the browser test showing it (a driver,
  a client-side race) is stated on its spec page, or
  in the module's docstring or leading comment at implementation.

## Every file is tagged

Every layer page states at least one thing a test proves, and every test file
names a statement. The
exceptions: the two deployment pages (`user_guide/docker.md`,
`user_guide/viewer_server_docker.md`), which no test here can prove, and a unit
test file, which pairs with its module by name (`test_main.py` also with
`__main__.py`). `docs/user_guide/creds.md` "Why" is the example of a decision
beside its statement; `docs/spec/mcp.md` "Why a param value is matched
as the page's text" is one that spans pages, on the page stating its rule.

## Writing a doc

Every docs edit ends with the `devpowers:shortify` checklist on the pages you
touched; it owns brevity, heading depth and link hygiene. The house style on
top of it:

- A change to an existing feature is a section on its page.
- A guide page holds no architecture or design: it keeps one line on what the
  user sees and links down to the page that explains it.
- Proposals go in `future.md` and move into the feature's page when they ship.
- On a guide page, the opening paragraph names the route (`/dashboard`,
  `/explorer`, …) and links the neighboring pages a reader may have meant
  instead.
- UI labels are **bold**, exactly as the screen shows them. A page about a
  screen may open with a layout sketch; the `devpowers:ascii-sketch` skill draws it.
- `docs/spec/api.md` lists the endpoints and links the topic pages that hold the rest. A guide page names an
  endpoint only where you call it yourself, and links to the spec page; bodies and
  responses are not repeated.
- Links are relative, `./page.md#anchor`. Code is named only when the reader
  must open it, as a module or package path. Code and docstrings that back-link
  a heading quote it word for word, so grep for the old text when renaming one.
- Example names are invented (`sales_reporting`, `example.internal`), per the
  root `AGENTS.md` privacy rule.

## Writing a test

- Frontend unit tests cover pure TypeScript logic, with no React rendering.
- Backend tests ship in the wheel and run from the installed package in the
  release workflow, so a test may import only from `queryview` and its own
  directory — never from `e2e/`.
- Example data follows the root `AGENTS.md` privacy rule: invented names only.

Run backend tests with `uv run --group test pytest` (its `testpaths` cover
`backend/queryview` and `scripts`), frontend ones with `npm test -w frontend`,
and the browser suite with `npm run e2e`. `CONTRIBUTING.md` covers installing
the tooling and the full command set.

## Backend tests

- `backend/queryview/conftest.py` already isolates `DATA_DIR` per session
  (autouse). Reuse its fixtures instead of building your own: `default_ws_id`,
  `clone_base`, `git_env` (a bare remote wired to the default workspace),
  `wipe_workspace_entities`.
- Async store functions are called with `asyncio.run(...)`; a module-level
  `_run` helper is the pattern.
- Driver behavior that every driver must share goes in
  `drivers/test_contract.py`, parameterized over `DRIVERS`; a new driver only
  needs a `SAMPLES` entry there. Dialect SQL and real-database checks go in
  that driver's own `test_<driver>.py`.
- Cypher and Bolt behavior goes in `drivers/test_neo4j.py`, against the fake
  driver `fake_bolt` builds there; graph values are made with the `neo4j`
  package's own classes.

## Browser tests

- Needs ClickHouse on `:8123`, Postgres on `:5432`, MySQL on `:3306`, Neo4j on `:7687` and a built SPA
  (`npm run build:e2e`, a 2s session heartbeat). In the Claude Code web
  container, the `claudeai-run` skill starts the databases.
- `e2e/fixtures.ts` holds the navigation helpers, seeds and MCP client; extend
  them before writing a new click sequence.
- Locate elements by `data-testid` (`page.getByTestId(...)`), adding a
  kebab-case attribute in the component when missing (`db-picker`,
  `ch-connect`). Assert with `expect` (15 s default), not sleeps.
- Every test gets its own backend session (the `context` fixture). Seed data
  with the worker-scoped `seeds` fixture (`await seeds.duckdb()`); each worker
  has its own ClickHouse/Postgres/MySQL database, `chDb()` — never hard-code `qvtest`.
- A test that opens on a connection takes `duckPage` (the seeded DuckDB file) or
  `neo4jPage` in place of `page`; other databases call `connect(page, c, seed)`.
- Neo4j Community has one user database, shared by every worker. Neo4j tests
  go in `e2e/neo4j.spec.ts`, on `neo4jPage`: only read the
  seeded graph, and write under a `Qv*` label of the test's own, listed in
  `GRAPH_DROP`. Neo4j does not join `CASES`: those run SQL on an `items` table.
- `shot(label)` saves a screenshot only under `E2E_SHOTS=1`.
- `BASE_URL=http://localhost:5173 npx playwright test` runs against a server
  you started, on one worker. Start that server with `DATA_DIR` set to a
  scratch folder; the suite refuses one on the default `~/.queryview`, and
  `AGENT_FILE_PATHS` to `qv-e2e-agent` in the system temp folder, where the seeded files are.
