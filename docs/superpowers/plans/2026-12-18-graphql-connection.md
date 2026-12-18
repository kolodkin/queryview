# GraphQL Connection Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A `graphql` connection type: connect with a header or OAuth client credentials, browse root query fields, run and page queries, refuse mutations outside Scripts.

**Architecture:** One new driver, `backend/queryview/drivers/graphql.py`, implementing the existing `Driver` protocol over `httpx`, modelled on the Neo4j driver (untyped nested values, no SQL wrapping). Paging rides on variables the query declares; a cursor travels in a `ContextVar` and on `RowsResult`, so no other driver's signature changes. The frontend gains a form entry and a cursor mode in the Explorer pager.

**Tech Stack:** Python 3.11+, `httpx` (already a dependency), FastAPI, React/TypeScript, Playwright. Test-only: `graphql-core` for the mock server.

**Spec:** `docs/superpowers/specs/2026-12-14-graphql-connection-design.md`

## Global Constraints

- No new runtime dependency. `graphql-core` joins the `test` dependency group only, and is imported only by `graphql_mock.py`.
- Every task follows the project `vmodel` skill: statement with a `<!-- req: slug -->` in the doc of record first, then a failing test naming `# req: architecture/graphql/<slug>` (or `// req: user_guide/...` in e2e), then code. Unit tests name no ID.
- `uv run`, never `python -m` directly. Imports at file top. No `__all__`.
- Invented example names only (`items`, `example.internal`). No `Co-Authored-By` or other AI attribution in commits.
- Size cap: `MAX_RESPONSE_BYTES = 20 * 1024 * 1024`.
- Cursor label: `cursor` on the first page, else `cursor …` plus the cursor's last 5 characters; whole value in the `title`.
- Docs edits end with the `devpowers:shortify` checklist.

## Decisions the spec left open

- **One secret field.** Config key `password` holds the header's value, or the client secret when `token_url` is filled. The form labels it **Secret**. This reuses the existing blank-on-read and keep-on-edit handling in `connect.py`, which is keyed on `password`.
- **Types are fetched when the list loads, not on pick.** The Explorer's table entry must already carry its runnable query, so `list_tables` asks for the root fields, then the types they return in batched `__type` requests (50 aliases per request), never `__schema { types }`.
- **Cursor transport.** `page_cursor: ContextVar[str | None]` in `drivers/base.py`, set by the query route, as `query_timeout` already is.
- **Mock server** is spawned by the tests themselves (a pytest fixture, a Playwright worker fixture), so CI and `claudeai/run.sh` do not change.
- **Describe** runs the query for one row and names the columns from it.

## Review Focus

1. A response that is not JSON (an HTML error page, a 404) shows `HTTP <status>` and the first 200 characters, not a traceback. Test in Task 2.
2. `errors` beside partial `data` shows the error, not the partial rows. Test in Task 2.
3. `mutation` hidden behind a comment, a string, or a leading fragment is still refused; the word `mutation` inside a string or as a field name is not. Test in Task 2.
4. A query declaring only `$limit` (no `$offset`) still pages correctly past page 1. Test in Task 3.
5. A cursor-paged result whose list is empty or whose `pageInfo` is missing disables **Next** rather than looping. Test in Task 3.

---

### Task 1: Mock GraphQL server

**Files:**
- Create: `backend/queryview/drivers/graphql_mock.py`, `backend/queryview/drivers/conftest.py`
- Test: `backend/queryview/drivers/test_graphql_mock.py`
- Modify: `pyproject.toml` (`test` group: `graphql-core>=3.2`), `uv.lock`

**Interfaces:**
- Produces: `graphql_mock.app` (FastAPI), `graphql_mock.serve(port: int = 0) -> tuple[uvicorn.Server, int]` (starts in a daemon thread, returns once listening), a `__main__` block that prints `listening on <port>` and blocks, and the session-scoped pytest fixture `gql -> str` (base URL, no trailing slash).
- Routes: `POST /graphql` (open), `POST /secure` (needs `Authorization: Bearer <issued token>` or `X-Api-Key: k1`, else 401), `POST /noschema` (answers any query containing `__schema` or `__type` with `{"errors":[{"message":"introspection is disabled"}]}`), `POST /token` (form `grant_type=client_credentials`, `client_id=qv`, `client_secret=s3cret` → `{"access_token":"tok-<n>","expires_in":3600}`, else 401), `POST /revoke` (forgets every issued token).
- Schema (SDL, built with `graphql.build_schema`, executed with `graphql.graphql_sync`):

```graphql
type Query {
  items: [Item!]!
  item(id: ID!): Item
  itemsPaged(limit: Int, offset: Int): [Item!]!
  itemsTake(take: Int, skip: Int): [Item!]!
  itemPage(page: Int, perPage: Int): ItemPage!
  itemsConnection(first: Int, after: String): ItemConnection!
  shop: Shop!
  failing: String
}
type Mutation { addItem(name: String!): Item! }
type Item { id: ID! name: String! price: Float tags: [String!]! owner: Owner }
type Owner { name: String! }
type Shop { name: String! open: Boolean! }
type ItemPage { info: PageMeta! results: [Item!]! }
type PageMeta { count: Int! }
type ItemConnection { pageInfo: PageInfo! edges: [ItemEdge!]! }
type ItemEdge { cursor: String! node: Item! }
type PageInfo { endCursor: String hasNextPage: Boolean! }
```

- Data: 250 items, `id` `"1"`…`"250"`, `name` `item-001`…`item-250`, `price` equal to the number, `tags` `["even"]` or `["odd"]`, `owner` `{name: "owner-<n mod 3>"}`. `items` returns the first 3. Defaults: `limit`/`take`/`perPage`/`first` 20, `page` 1. A cursor is `base64("cursor:<index of last item>")`. `shop` is `{name: "corner", open: true}`. `failing` raises `boom`. `addItem` appends and returns the item.

- [ ] **Step 1: Write the failing tests** in `test_graphql_mock.py` (unit, no ID): `{ itemsPaged(limit: 2, offset: 5) { id } }` on `/graphql` gives ids `["6","7"]`; `/secure` without a header is 401 and with `X-Api-Key: k1` is 200; `/token` with the right form returns a token that `/secure` accepts and `/revoke` then invalidates; `/noschema` rejects `{ __schema { queryType { name } } }` and still answers `{ shop { name } }`.
- [ ] **Step 2: Run** `uv run --group test pytest backend/queryview/drivers/test_graphql_mock.py -v`. Expected: FAIL, module not found.
- [ ] **Step 3: Implement** `graphql_mock.py` and the `gql` fixture in `drivers/conftest.py`.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** `Mock GraphQL server for driver tests`.

### Task 2: Driver core — config, auth header, request, rows, read-only

**Files:**
- Create: `backend/queryview/drivers/graphql.py`, `docs/architecture/graphql.md`
- Modify: `backend/queryview/drivers/__init__.py` (register `GraphqlDriver()` after `Neo4jDriver()`), `backend/queryview/drivers/test_contract.py` (`SAMPLES["graphql"]`), `CONTRIBUTING.md` (page list)
- Test: `backend/queryview/drivers/test_graphql.py`

**Interfaces:**
- Consumes: the `gql` fixture.
- Produces:
  - `GraphqlConfig(url: str, header: str = "Authorization", password: str = "", token_url: str = "", client_id: str = "", scope: str = "", audience: str = "")`, frozen dataclass.
  - `parse_graphql_config(body) -> tuple[GraphqlConfig | None, str | None]`: `url` must be `http://` or `https://`, else `"valid URL required"`; blank `header` becomes `Authorization`; `token_url`, when given, is held to the same rule.
  - `MAX_RESPONSE_BYTES`.
  - `async def post(config: GraphqlConfig, query: str, variables: dict[str, Any], timeout: float) -> dict[str, Any]`: returns the response's `data`; raises on transport failure, non-JSON, `errors`, or an oversized body.
  - `operation_refusal(text: str) -> Err | None`.
  - `rows_of(data: Any) -> tuple[list[Any] | None, dict[str, Any] | None]`: the row list and its sibling `pageInfo`.
  - `to_rows(data: dict[str, Any]) -> QueryRows`.
  - `class GraphqlDriver`: `type = "graphql"`, `requires_database = False`, `ident_quote = '"'`, `backslash_escapes = True`, `doubles_quotes = False`; in this task `parse_config`, `config_to_dict`, `config_from_dict`, `test`, `list_databases` (`DatabasesResult([])`), `run_sql`, and stubs returning `Err("not implemented")` for the rest so the protocol check passes.
- Rules:
  - Header: sent as `{config.header: config.password}` when `password` is non-blank and `token_url` is blank.
  - Body is streamed; past `MAX_RESPONSE_BYTES` the download stops with `response over 20 MB: add the API's limit argument, or declare $limit and $offset`.
  - `errors` present: `GraphQLError: ` plus the messages joined by `; `, whatever the HTTP status and whatever `data` holds.
  - Not JSON, or no `data` and no `errors`: `HTTP <status>: <first 200 characters>`.
  - `operation_refusal`: blank `#` comments, `"…"` and `"""…"""` strings; a word `mutation` or `subscription` at brace depth 0 refuses with `refused: only a query runs here, not a mutation or subscription`.
  - `rows_of`: breadth-first from the root through dicts only; the first value that is a list whose items are all dicts wins (an empty list counts). Items that all hold a dict under `node` are replaced by that dict. `pageInfo` is read from the dict that holds the list.
  - `to_rows`: with a row list, one row per item, columns the union of keys in first-seen order; without one, a single row with a column per root field. Cells go through `to_json_value`. A column's type is the name of its first non-null value: `String`, `Integer`, `Float`, `Boolean`, `List`, `Map`; blank when all null.
  - `test`: `{ __typename }`, message `Connected — __typename returned <value>`.
  - `run_sql`: refusal first, then the query as written, at most `max_rows` rows, `RUN_SQL_TIMEOUT_SECONDS`.

- [ ] **Step 1: Write `docs/architecture/graphql.md`**, copying the shape of `neo4j.md`, with sections and IDs: Connection `auth-header`, Values `values`, Errors `errors`, Size cap `size-cap`, Read-only `read-only`. Add the page to `CONTRIBUTING.md`.
- [ ] **Step 2: Write the failing tests** in `test_graphql.py`, each under its `# req: architecture/graphql/<slug>`:
  - `values`: `{ items { id name price tags owner { name } } }` gives 3 rows, columns `id,name,price,tags,owner`, types `String,String,Float,List,Map`, first row `["1","item-001",1.0,["odd"],{"name":"owner-1"}]`. `{ itemPage(perPage: 2) { info { count } results { id } } }` gives 2 rows of column `id`. `{ itemsConnection(first: 2) { pageInfo { endCursor hasNextPage } edges { node { id } } } }` gives rows `[["1"],["2"]]`. `{ shop { name open } }` gives one row, column `shop`, value `{"name":"corner","open":true}`.
  - `auth-header`: `/secure` with `header="X-Api-Key", password="k1"` connects; with a blank password `test()` is `ok: False`.
  - `errors`: `{ failing }` is `Err` with message `GraphQLError: boom`; `{ failing shop { name } }` is also that `Err`; a config whose URL is the mock's `/token` gives a message starting `HTTP `.
  - `size-cap`: with `MAX_RESPONSE_BYTES` monkeypatched to 200, `{ itemsPaged(limit: 250) { id name } }` is `Err` starting `response over`.
  - `read-only`: `run_sql` of `mutation { addItem(name: "x") { id } }` is refused and a following `{ itemsPaged(limit: 250, offset: 250) { id } }` is empty; `# c\n mutation {…}` and `fragment F on Item { id } mutation {…}` are refused; `{ items { name } } # mutation` and `{ item(id: "mutation") { id } }` are not.
  - `parse_graphql_config` and `rows_of` edge cases go under the `auth-header` and `values` IDs: this file is not a unit test file.
- [ ] **Step 3: Add `SAMPLES["graphql"]`**: `GraphqlConfig("http://h/graphql")`, body `{"url": "http://h/graphql"}`, `requires_database=False`.
- [ ] **Step 4: Run** `uv run --group test pytest backend/queryview/drivers/test_graphql.py backend/queryview/drivers/test_contract.py -v`. Expected: FAIL (module missing).
- [ ] **Step 5: Implement** `graphql.py` as specified and register the driver.
- [ ] **Step 6: Run** the same command. Expected: PASS, except `test_sorting_by_a_name_with_the_quote_character_is_an_error[graphql-*]`, which Task 3 makes pass. Mark nothing as skipped; go straight to Task 3 before committing if it fails.
- [ ] **Step 7: Commit** `GraphQL driver: connect, values, errors, read-only` (with Task 3 if Step 6 left the contract test red).

### Task 3: Paging, order by, cursor, CSV, describe

**Files:**
- Modify: `backend/queryview/drivers/graphql.py`, `backend/queryview/drivers/base.py`, `docs/architecture/graphql.md`, `docs/architecture/overview.md` (driver contract: the cursor)
- Test: `backend/queryview/drivers/test_graphql.py`

**Interfaces:**
- Produces in `base.py`: `page_cursor: ContextVar[str | None] = ContextVar("page_cursor", default=None)`; `RowsResult` gains `cursor_paged: bool = False` and `next_cursor: str | None = None`.
- Produces in `graphql.py`:
  - `declared_variables(text: str) -> set[str]`: names declared between the operation keyword and its first `{`, comments and strings blanked.
  - `page_variables(declared: set[str], limit: int, offset: int, cursor: str | None) -> tuple[dict[str, Any], str]`: the variables to send and the mode, one of `"cursor"`, `"server"`, `"client"`.
  - `GraphqlDriver.run_query`, `export_csv`, `describe_query`.
- Rules:
  - Mode: `after` declared → `cursor`; else `offset` or `page` declared → `server`; else `client`.
  - Values, only for declared names: `limit`, `perPage`, `first` = `limit` in `cursor` and `server` modes and `offset + limit` in `client` mode; `offset` = `offset`; `page` = `offset // limit + 1`; `after` = the cursor (JSON null on the first page).
  - `client` mode slices the row list `[offset : offset + limit]` after it arrives.
  - `cursor` mode returns `RowsResult(rows, cursor_paged=True, next_cursor=…)`: `pageInfo.endCursor` when `pageInfo.hasNextPage` is true and the row list is non-empty, else `None`.
  - Order by: `build_order_by(order_by, '"', backslash_escapes=True)` is called first, for its refusal; rows are then sorted in Python, last key first, nulls last, numbers as numbers, anything else by its JSON text. `client` mode sorts before slicing.
  - `export_csv`: the same page, dicts and lists written as JSON text, as the Neo4j driver does.
  - `describe_query`: refusal first, then the page with `limit=1, offset=0`; one field per column with the type named as in Task 2.

- [ ] **Step 1: Extend `graphql.md`** with Paging `paging` (the three-row table from the spec, and the `client` fallback), Cursor `cursor`, Order by `order-by`.
- [ ] **Step 2: Write the failing tests** (`run_query` unless said):
  - `paging`: `query($limit: Int, $offset: Int) { itemsPaged(limit: $limit, offset: $offset) { id } }` at `limit=5, offset=10` gives ids `11`…`15`. `query($page: Int, $perPage: Int) { itemPage(page: $page, perPage: $perPage) { results { id } } }` at `limit=5, offset=10` gives `11`…`15`. `{ itemsPaged(limit: 30) { id } }` at `limit=5, offset=10` gives `11`…`15`. `query($limit: Int) { itemsPaged(limit: $limit) { id } }` at `limit=5, offset=10` gives `11`…`15`.
  - `cursor`: `query($first: Int, $after: String) { itemsConnection(first: $first, after: $after) { pageInfo { endCursor hasNextPage } edges { node { id } } } }` at `limit=100` is `cursor_paged` with `next_cursor` the base64 of `cursor:99`; with `page_cursor` set to that value the first id is `101`; the third page (`201`…`250`) has `next_cursor is None`. The same query without `pageInfo` in the selection has `next_cursor is None`. A non-cursor query has `cursor_paged is False`.
  - `order-by`: `{ items { id price } }` ordered by `price DESC` gives ids `3,2,1`; a row with a null `price` sorts last in both directions.
  - `values` (extend): `export_csv` of `{ items { id tags } }` is `id,tags\n1,"[""odd""]"\n2,"[""even""]"\n3,"[""odd""]"`; `describe_query` of `{ items { id price } }` is `[{"name":"id","type":"String"},{"name":"price","type":"Float"}]`.
- [ ] **Step 3: Run** `uv run --group test pytest backend/queryview/drivers/test_graphql.py backend/queryview/drivers/test_contract.py backend/queryview/drivers/test_base.py -v`. Expected: the new tests FAIL.
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run** the same command. Expected: PASS, the contract suite included.
- [ ] **Step 6: Commit** `GraphQL driver: paging by variables, cursor, order by, CSV`.

### Task 4: OAuth client credentials

**Files:**
- Modify: `backend/queryview/drivers/graphql.py`, `docs/architecture/graphql.md`
- Test: `backend/queryview/drivers/test_graphql.py`

**Interfaces:**
- Produces: `async def access_token(config: GraphqlConfig, timeout: float, fresh: bool = False) -> str`, and a module-level cache keyed by `(token_url, client_id, scope, audience)` holding `(token, expires_at)`.
- Rules: used when `token_url` is non-blank. Request: form `grant_type=client_credentials`, `client_id`, `client_secret` (= `config.password`), plus `scope` and `audience` when non-blank. The token is sent as `Authorization: Bearer <token>` (the `header` field is ignored). It is reused until 30 seconds before `expires_in` (default 3600 when absent). A 401 from the GraphQL endpoint fetches a fresh token and retries the request once. A token endpoint failure reads `token request failed: HTTP <status>`.

- [ ] **Step 1: Add** the OAuth section to `graphql.md` with ID `oauth`.
- [ ] **Step 2: Write the failing tests** under `oauth`, against `/secure` with `token_url=<gql>/token, client_id="qv", password="s3cret"`: `test()` is ok; two queries issue one token (assert via the token's number in a `{ shop { name } }` run before and after, by counting `/token` calls the mock exposes as `graphql_mock.issued`); after `POST /revoke` the next query still succeeds; a wrong secret gives `token request failed: HTTP 401`.
- [ ] **Step 3: Run** `uv run --group test pytest backend/queryview/drivers/test_graphql.py -k oauth -v`. Expected: FAIL.
- [ ] **Step 4: Implement**, adding the `issued` counter to `graphql_mock.py`.
- [ ] **Step 5: Run** the same command. Expected: PASS.
- [ ] **Step 6: Commit** `GraphQL driver: OAuth client credentials`.

### Task 5: Explorer list from introspection

**Files:**
- Modify: `backend/queryview/drivers/graphql.py`, `docs/architecture/graphql.md`
- Test: `backend/queryview/drivers/test_graphql.py`

**Interfaces:**
- Produces: `browse_query(field: dict[str, Any], types: dict[str, dict[str, Any]]) -> str | None` and `GraphqlDriver.list_tables`.
- Rules:
  - Request 1: `{ __schema { queryType { fields { name args { name defaultValue type { …3 ofType levels } } type { …3 ofType levels } } } } }`.
  - Request 2: the object types those fields return, as `t0: __type(name: "…") { name fields { name args { … } type { … } } }` aliases, 50 per request. Request 3, the same for object types one level down that request 2 revealed, only for types with no scalar field of their own or that hold `edges`.
  - A root field is listed when none of its arguments is non-null without a default, and its generated selection is non-empty. Entries are `{"name", "rows": None, "bytes": None, "query"}`, sorted by name.
  - Selection of a type: its scalar and enum fields that need no argument. A type with `pageInfo` and `edges` or `nodes` selects `pageInfo { endCursor hasNextPage }` and `edges { node { scalars } }` or `nodes { scalars }`. A type with no scalar fields selects each object or list-of-object field (no required argument) with that type's scalars, one level only.
  - Paging arguments on the root field, first match wins: `first` and `after` → `$first`, `$after`; `page` with `perPage`, `pageSize` or `limit` → `$page`, `$perPage`; `limit` or `take` with `offset` or `skip` → `$limit`, `$offset`. Each variable is declared with the argument's own type, rendered from introspection (`Int`, `Int!`, `String`).
  - Text: `query ($limit: Int, $offset: Int) { itemsPaged(limit: $limit, offset: $offset) { id name price } }`; with no paging arguments, `{ items { id name price } }`.
  - Introspection refused: `Err("the API does not allow introspection: write the query on the Query page")`.

- [ ] **Step 1: Add** the Explorer section to `graphql.md` with ID `browse`.
- [ ] **Step 2: Write the failing tests** under `browse`: `list_tables` on `/graphql` names exactly `itemPage, items, itemsConnection, itemsPaged, itemsTake, shop` (`item` needs an argument, `failing` has nothing to select). Assert the exact query text for `items`, `itemsPaged`, `itemsTake` (`take: $limit, skip: $offset`), `itemPage` (`query ($page: Int, $perPage: Int) { itemPage(page: $page, perPage: $perPage) { info { count } results { id name price } } }`), `itemsConnection` and `shop`. Every listed query runs through `run_query` at `limit=5, offset=0` without error, and `itemsConnection`'s is `cursor_paged`. On `/noschema` the result is the `Err` above while `run_query` of `{ shop { name } }` works.
- [ ] **Step 3: Run** `uv run --group test pytest backend/queryview/drivers/test_graphql.py -k browse -v`. Expected: FAIL.
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run** the same command. Expected: PASS.
- [ ] **Step 6: Commit** `GraphQL driver: Explorer lists root query fields`.

### Task 6: Scripts, agent access, dashboard string quoting

**Files:**
- Modify: `backend/queryview/drivers/graphql.py`, `backend/queryview/drivers/base.py`, each other driver file (one attribute), `backend/queryview/dashboard_params.py`, `backend/queryview/dashboard_queries.py`, `backend/queryview/mcp_server.py`, `backend/queryview/drivers/split_cases.json`, `frontend/src/app/scriptRun.ts`, `docs/architecture/graphql.md`, `docs/architecture/scripts.md`, `docs/architecture/mcp.md`
- Test: `backend/queryview/drivers/test_graphql.py`, `backend/queryview/test_mcp_connections.py`, `backend/queryview/test_dashboard_params.py`, the existing split-case tests on both sides

**Interfaces:**
- Produces: `Driver.string_quote: str` (`"'"` on the six existing drivers, `'"'` on GraphQL); `Dialect.string_quote: str = "'"`, filled by `dialect_of`; `GraphqlDriver.execute_script`.
- Rules:
  - `split_statements(sql, "graphql")` and its TypeScript mirror return the whole trimmed text as one statement (none when blank).
  - `execute_script`: through `run_script(..., dialect="graphql")`; mutations allowed; `SCRIPT_TIMEOUT_SECONDS`; a result with a row list shows its rows (at most `SCRIPT_ROW_CAP + 1` fetched), otherwise the single row of root fields.
  - `_quote_literal` wraps in `dialect.string_quote` and escapes that character, not always `'`.
  - `_AGENT_DRIVERS` gains `"graphql"`; `add_connection`'s docstring names it and its `config` (`{url, header?, password?, token_url?, client_id?, scope?, audience?}`).

- [ ] **Step 1: Docs.** `graphql.md` Scripts section, ID `script`; a line in `scripts.md` on the no-split dialect; `mcp.md` where it lists the drivers an agent may add.
- [ ] **Step 2: Write the failing tests:** `script`: `execute_script` of `mutation { addItem(name: "new; one") { id name } }` returns one `ok` statement whose rows are `[["251","new; one"]]` (assert via a fresh mock state: the fixture resets items before the test). A `split_cases.json` case `"graphql is one statement"` with a `;` inside the document. In `test_dashboard_params.py`: a text value `a"b` on a dialect with `string_quote='"'`, backslash escapes on, substitutes as `"a\"b"`. In `test_mcp_connections.py`: `add_connection` with `type="graphql"` and the `gql` URL returns `ok`.
- [ ] **Step 3: Run** `uv run --group test pytest backend/queryview -k "graphql or split or dashboard_params or mcp_connections" -q` and `npm test -w frontend`. Expected: the new cases FAIL.
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run** both commands. Expected: PASS.
- [ ] **Step 6: Commit** `GraphQL: scripts, agent connections, double-quoted dashboard values`.

### Task 7: Query API cursor, connect form, Explorer cursor pager

**Files:**
- Modify: `backend/queryview/app.py` (`db_query`), `backend/queryview/connect.py` (`_rows_reply`), `frontend/src/app/drivers.ts`, `frontend/src/app/ExplorerView.tsx`, `docs/architecture/api.md`, `docs/user_guide/connect.md`, `docs/user_guide/creds.md`, `docs/user_guide/explorer.md`, `docs/user_guide/query.md`, `docs/user_guide/scripts.md`, `docs/user_guide/mcp.md`, `README.md`, `pyproject.toml` (description)
- Create: `frontend/src/core/results/cursorLabel.ts`
- Test: `frontend/src/core/results/cursorLabel.test.ts`, `backend/queryview/test_api_db.py`

**Interfaces:**
- Consumes: `page_cursor`, `RowsResult.cursor_paged`, `RowsResult.next_cursor`.
- Produces:
  - Wire: `POST /api/db/query` accepts `cursor?: string`; a cursor-paged answer adds `"cursor_paged": true` and `"next_cursor": string | null`. Both branches of `db_query` (session and named connection) and CSV honour `cursor`.
  - `cursorLabel(cursor: string | null): string`: `null` or `''` → `cursor`; otherwise `cursor …` plus the last 5 characters.
  - Form entry `graphql`: label `GraphQL`, blurb `API over HTTP`, mark `GQ`, test ids `graphql-form`, `gql-test`, `gql-connect`, `gql-result`; fields `name` (default `graphql`), `url` **URL**, `header` **Header** (default `Authorization`), `password` **Secret** (password), `token_url` **Token URL**, `client_id` **Client ID**, `scope` **Scope**, `audience` **Audience**; field test ids `gql-<key>`.
  - Pager in cursor mode (state: `cursorPaged`, `cursor`, `nextCursor`): **Previous** disabled; **Next** disabled when `nextCursor` is null, and sends `cursor: nextCursor`; `explorer-offset` shows `cursorLabel(cursor)` with `title={cursor ?? ''}`; **Refresh**, a new **Limit**, a sort change and picking the field again send no cursor.

- [ ] **Step 1: Docs.** `api.md`: the `cursor` field and the two reply fields, ID `query-cursor`. `explorer.md`: a "Cursor paging" section, ID `cursor-paging`. `connect.md`: the GraphQL form and its two sign-in modes, ID `graphql-connect`. `creds.md`: the secret and the in-memory token. `query.md`: "GraphQL" section with the three variable styles and the read-only rule, ID `graphql-query`. `scripts.md`, `mcp.md`: one line each, linking down. `README.md` and `pyproject.toml`: add GraphQL to the lists of what QueryView connects to.
- [ ] **Step 2: Write the failing tests.** `cursorLabel.test.ts` (unit): `cursorLabel(null)` is `cursor`; `cursorLabel('eyJpZCI6IjkwNDYyMjczIn0')` is `cursor …czIn0`; `cursorLabel('abc')` is `cursor …abc`. `test_api_db.py`, `# req: architecture/api/query-cursor`: connect a session to the `gql` URL, post the `itemsConnection` query with `limit: 100`; the answer has `cursor_paged: true` and a `next_cursor`; posting it back as `cursor` gives first id `101`; a `{ items { id } }` answer has no `cursor_paged` key.
- [ ] **Step 3: Run** `uv run --group test pytest backend/queryview/test_api_db.py -k cursor -v` and `npm test -w frontend`. Expected: FAIL.
- [ ] **Step 4: Implement** route, reply, form entry, label and pager.
- [ ] **Step 5: Run** both commands, then `npm run build -w frontend` (type check). Expected: PASS.
- [ ] **Step 6: Commit** `GraphQL: connect form, cursor on the query API, Explorer cursor pager`.

### Task 8: Browser test, full suites, clean-up

**Files:**
- Create: `e2e/graphql.spec.ts`
- Modify: `e2e/fixtures.ts`, `e2e/acceptance.spec.ts` only if a guide page's opening goal changed, `docs/superpowers/specs/2026-12-14-graphql-connection-design.md` and this plan (delete both)

**Interfaces:**
- Consumes: `uv run python -m queryview.drivers.graphql_mock` printing `listening on <port>`.
- Produces in `fixtures.ts`: worker-scoped `seeds.graphql(): Promise<string>` (spawns the mock once per worker, resolves to its base URL, kills it on teardown) and `connectGraphql(page, url)`.

- [ ] **Step 1: Write the failing spec**, each test under its `// req:` comment:
  - `user_guide/connect/graphql-connect`: fill **URL** with `<mock>/graphql`, **Test** shows `Connected`, **Connect** lands with no database picker.
  - `user_guide/explorer/cursor-paging`: pick `itemsConnection`; `explorer-prev` is disabled and `explorer-offset` reads `cursor`; **Next** makes it read `cursor …` followed by 5 characters and the first row's id `101`; **Refresh** returns to id `1`.
  - `user_guide/explorer/cursor-paging` (contrast): pick `itemsPaged`; **Next** shows `offset 100` and `explorer-prev` is enabled.
  - `user_guide/query/graphql-query`: on the Query page a `mutation { addItem(name: "x") { id } }` shows the refusal message.
- [ ] **Step 2: Run** `npm run build:e2e && npx playwright test e2e/graphql.spec.ts --trace off`. Expected: FAIL on the missing fixture.
- [ ] **Step 3: Implement** the fixture and helper; add `data-testid`s only where missing.
- [ ] **Step 4: Go up the V**, side by side: `uv run --group test pytest backend/queryview scripts`; `npm test -w frontend`; `npx playwright test e2e/graphql.spec.ts e2e/acceptance.spec.ts e2e/explorer.spec.ts e2e/neo4j.spec.ts --trace off` (the `claudeai-run` skill starts the databases); `uv run python scripts/vmodel_check.py --strict`. Expected: all pass, checker exits 0.
- [ ] **Step 5: Delete** the spec and this plan, fix links to them, run the `devpowers:shortify` checklist on the touched docs.
- [ ] **Step 6: Commit** `GraphQL connection: browser test; remove the shipped design and plan`.
