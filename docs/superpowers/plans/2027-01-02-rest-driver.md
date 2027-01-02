# REST API Connections Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Browse a REST API in QueryView with each GET endpoint as a table, from an OpenAPI schema URL or a typed endpoint list.

**Architecture:** One `rest` driver runs a request line (`GET /path?x=1&limit=$limit`). A pure parser turns a schema into the endpoint list; typed endpoints give the same list. The Explorer builds the request line from a parameter form.

**Tech Stack:** Python 3.11+, httpx, pyyaml, FastAPI; React, TypeScript, Tailwind; pytest, vitest, Playwright.

**Spec:** [2027-01-02-rest-driver-design.md](../specs/2027-01-02-rest-driver-design.md). Read it with this plan: it holds the exact rules, messages and why.

## Global Constraints

- No new dependency.
- Only GET is ever sent to the API. The one POST is the OAuth token request.
- A secret goes only to the base URL's host and the **Token URL**. Redirects are not followed.
- Limits: 20 MB per answer and per schema; endpoint list cached 10 minutes.
- No automated test calls a public API. Example data is invented.
- No imports inside functions, no `__all__`, no AI attribution in commits.
- Load the `vmodel` skills first. In every task the doc statement (tagged `connect|explorer|query|scripts|dashboard, rest, …`) is written before its test, and the test names it with `req:`. End with `uv run python scripts/vmodel_check.py --strict`, exit 0.
- Locally run lint, types and the touched test files only; CI runs the full suites.
- Each user-visible task adds to **Unreleased** in `CHANGELOG.md`.

## Review Focus

- The user pastes the API's documentation page, not its schema: the error says it is a web page, not an OpenAPI schema. (Task 4)
- A search matches nothing: no rows, not one row reading `count 0`. (Task 2)
- A value holds `&`, `/`, `;`, `#`, `$limit` or an accent: it reaches the API as that exact value. (Tasks 2, 5, 7)
- The answer is empty (204) or HTML under a 200: a readable error, not a JSON parser message. (Task 2)
- A schema refers to itself, or writes `type: [string, "null"]`: it still loads, and the type reads `string`. (Task 3)

## Files

| File | Holds |
| --- | --- |
| `backend/queryview/drivers/http_api.py` (new) | OAuth token, capped request, row search, page sort; from `graphql.py` |
| `backend/queryview/drivers/openapi.py` (new) | schema document to `Schema`; no network |
| `backend/queryview/drivers/rest.py` (new) | config, request line, paging, rows, driver |
| `backend/queryview/drivers/rest_mock.py` (new) | mock API for pytest and e2e |
| `frontend/src/app/restRequest.ts` (new) | form values to request line; URL state |
| `frontend/src/app/RestForm.tsx` (new) | the parameter form |
| `docs/specs/rest.md` (new) | the driver's spec page, listed in `CONTRIBUTING.md` |

---

### Task 1: Shared HTTP code

**Files:** Create `drivers/http_api.py`. Modify `drivers/graphql.py`, `drivers/test_graphql.py` (patched names only). Test: `drivers/test_http_api.py`.

**Interfaces (produces):**

```python
MAX_RESPONSE_BYTES = 20 * 1024 * 1024
TOKENS: dict[tuple[str, ...], tuple[str, float]]
class ApiError(Exception): ...          # its message is what the user reads
def message(e: BaseException) -> str
class Auth(Protocol): header, password, token_url, client_id, scope, audience  # all str
class Reply(NamedTuple): status: int; headers: httpx.Headers; body: bytes
async def access_token(auth: Auth, timeout: float, fresh: bool = False) -> str
async def request(auth: Auth | None, method: str, url: str, timeout: float, too_large: str,
                  json: Any = None, safe: bool = True) -> Reply
def rows_of(data: Any) -> tuple[list[Any] | None, dict[str, Any] | None]
def table_of(items: list[Any]) -> QueryRows     # the column and type half of to_rows
def sort_rows(rows: QueryRows, order_by: list[dict[str, Any]] | None) -> QueryRows
```

`request` keeps today's behavior: the shared client and one resend when `safe`, its own client otherwise, a fresh token once on a 401, `ApiError(too_large)` past the limit. `auth=None` sends no credentials.

- [ ] **Step 1:** Write `test_request_without_auth_sends_no_header` and `test_request_does_not_follow_a_redirect` (status 302 returned) against a small local FastAPI app. Run `uv run --group test pytest backend/queryview/drivers/test_http_api.py`; expect an import error.
- [ ] **Step 2:** Move the code; `graphql.py` uses it. In `test_graphql.py` change only which module is patched, never an assertion.
- [ ] **Step 3:** Run both test files, `test_contract.py`, ruff and pyright. Expect all green.
- [ ] **Step 4:** Commit `Drivers: share the HTTP API code`.

### Task 2: The driver, for typed endpoints

**Files:** Create `drivers/rest.py`, `drivers/rest_mock.py`, `docs/specs/rest.md`. Modify `drivers/__init__.py`, `drivers/base.py`, `drivers/split_cases.json`, `drivers/test_contract.py` (a `SAMPLES` entry), `conftest.py` (a `rest` fixture shaped like `gql`), `frontend/src/app/scriptRun.ts`, the query and scripts guides. Test: `drivers/test_rest.py`.

**Interfaces (produces):**

```python
@dataclass(frozen=True)
class RestConfig:
    schema_url: str = ""; base_url: str = ""; endpoints: str = ""   # one path a line
    header: str = "Authorization"; password: str = ""; token_url: str = ""
    client_id: str = ""; scope: str = ""; audience: str = ""; read_only: bool = False

def parse_rest_config(body: Any) -> tuple[RestConfig | None, str | None]
class Request(NamedTuple): path: str; query: list[tuple[str, str]]   # query still encoded
def parse_request(text: str) -> Request                     # raises ApiError
def fill_paging(r: Request, limit: int, offset: int) -> tuple[Request, str]  # "page" | "offset" | "client"
def rows_from(answer: Any) -> QueryRows                     # the five rules
class RestDriver: type = "rest"; requires_database = False
```

A table from `list_tables` is:

```python
{"name": "/breweries", "rows": None, "bytes": None,
 "query": "GET /breweries?page=$page&per_page=$limit",
 "params": [{"name", "in": "path" | "query", "type", "required", "options": [..] | None,
             "many": "repeat" | "comma" | None}],
 "paging": "page" | "offset" | "cursor" | None, "max_limit": int | None}
```

`"in": "path"` means "fills `{name}`", wherever a typed line put it. `cursor` comes only from a schema.

**Mock API** (`running()`, `reset()` and the printed port as in `graphql_mock.py`), under `/v1`, over 250 items:

| Path | Answers |
| --- | --- |
| `/items?page=&per_page=` | top-level list |
| `/things?limit=&offset=&search=&tag=` | `{count, next, previous, results}`; at most 50 a page |
| `/things/{id}` | one item holding `id` and a list of objects `owners` |
| `/plain` | an envelope of 250 items, no paging |
| `/echo` | one row: the query string and headers received |
| `/secure`, `/token` | as in the GraphQL mock |
| `/busy`, `/moved`, `/html`, `/nothing` | 429 with `Retry-After: 30`; 302 to another host; HTML with 200; 204 |

`HITS` records every request's path and headers.

- [ ] **Step 1:** Write the doc statements, then the failing tests.

```python
@pytest.mark.parametrize("text, error", [
    ("POST /items", "only GET runs here"), ("GET https://x.example.internal/a", "start the path with one /"),
    ("GET //x.example.internal/a", "start the path with one /"), ("GET /a/../b", "'..' is not allowed"),
    ("GET /a/%2e%2e/b", "'..' is not allowed"), ("GET /things/{id}", "fill in {id}"),
    ("GET /a\nGET /b", "one request at a time"),
])
def test_a_bad_request_line_is_refused_before_it_is_sent(rest, text, error): ...   # and HITS == []

@pytest.mark.parametrize("answer, rows", [
    ([{"a": 1}, {"a": 2}], [[1], [2]]),
    ({"id": 7, "owners": [{"name": "x"}]}, [[7, [{"name": "x"}]]]),
    ({"message": {"items": [{"a": 1}]}}, [[1]]),
    ({"count": 0, "results": []}, []), ({"message": {"total-results": 0, "items": []}}, []),
    ({"type": "FeatureCollection", "features": []}, []), ([], []),
    ({"name": "x", "tags": []}, [["x", []]]), ([{"page": 1}, [{"a": 1}]], [[[{"page": 1}, [{"a": 1}]]]]),
])
def test_rows_from(answer, rows): assert rows_from(answer).data == rows
```

Also, each its own test:
  - `$page` with limit 100, offset 200 sends `page=3&per_page=100`; `$offset` sends `offset=200`.
  - `/plain`, limit 100, offset 200 gives items 201-250.
  - OData `?$top=10` is sent unchanged; `?q=%24limit` arrives as the text `$limit`.
  - `?q=a%26b%2Fc%3Bd%23%C3%A9` reaches `/echo` as `a&b/c;d#é`.
  - Errors: `HTTP 429: … Try again in 30 seconds.`; `/moved` names the new address and its host gets nothing; `/html` and `/nothing` read `the answer is not JSON`.
  - The header secret and the OAuth token reach `/secure`.
  - Config: neither URL is `schema URL or base URL required`; base URL with no endpoints is `list at least one endpoint`; URLs must be http or https; an endpoint line not starting with one `/` is refused, naming the line.
  - Connect fetches the first endpoint with no `{name}`; with none, any HTTP answer from the base URL passes.
  - Scripts: two requests split at `;`, `#` lines skipped, a POST refused on a writable connection too. `$limit` is filled with 100, and 100 rows back sets `truncated`.
  - New `rest` entries in `split_cases.json`: a `'` or `--` in a value hides no `;`; a `#` line hides one; a `#` inside a line does not.
- [ ] **Step 2:** Run `test_rest.py`, `test_split_cases.py`, `test_contract.py`; expect failures.
- [ ] **Step 3:** Implement. `rest` masks only lines whose first character is `#`, in `mask_sql` and `maskSql`. Append the path to the base URL as text, so its encoding is kept.
- [ ] **Step 4:** Run them again, plus `npm test -w frontend -- scriptRun`, ruff and pyright. Expect green.
- [ ] **Step 5:** Commit `REST connections: the driver, for typed endpoints`.

### Task 3: Read a schema

**Files:** Create `drivers/openapi.py`. Test: `drivers/test_openapi.py`, with small invented schemas inline.

**Interfaces (produces):** `tables` are in Task 2's table shape.

```python
class Schema(NamedTuple): base_url: str; tables: list[dict[str, Any]]
def parse_schema(body: bytes, schema_url: str) -> Schema    # raises ApiError
```

- [ ] **Step 1:** Write failing tests, parametrized over OpenAPI 3.0 JSON, 3.1 YAML and Swagger 2.0 JSON where the rule applies to each:
  - base URL: absolute server; `/api/v3` resolved against the schema URL; none gives the schema's origin; Swagger `host` + `basePath` + `schemes`, `https` preferred; server variables take their defaults.
  - listed: GETs, sorted by path. Left out: other methods, a required header or cookie parameter, a success answer that is described and not JSON.
  - an operation's parameter replaces its path's one of the same name and place.
  - paging names from the spec, with the API's own spelling kept: `per_page` gives `?page=$page&per_page=$limit`; `rows` with `offset` gives `?rows=$limit&offset=$offset`. They are absent from `params`. `page` wins over `offset`. A cursor parameter (`cursor`, `after`, `starting_after`) with neither gives `"cursor"`, and is not offered.
  - `max_limit` from the size parameter's `maximum`.
  - `options` from `enum`, also an array's item enum. `many`: 3.x query arrays `repeat`, `explode: false` `comma`; Swagger `multi` `repeat`, otherwise `comma`.
  - `type: ["string", "null"]` reads `string`; a `format` replaces the type name (`date-time`).
  - a `$ref` loop loads; an external `$ref` leaves only that parameter out; a YAML response key `200` read as a number works.
  - `<!doctype html>` raises `this is a web page, not an OpenAPI schema`; other text raises `this is not an OpenAPI schema`.
- [ ] **Step 2:** Run `test_openapi.py`; expect an import error.
- [ ] **Step 3:** Implement. Parse JSON first, then YAML with `CSafeLoader`, falling back to `SafeLoader`.
- [ ] **Step 4:** Run, lint, types; expect green. Check by hand, not in a test, that the seven public schemas named in the spec parse. Commit `REST connections: read OpenAPI and Swagger schemas`.

### Task 4: Connect with a schema URL

**Files:** Modify `drivers/rest.py`, `drivers/rest_mock.py`, `mcp_server.py` (`_AGENT_DRIVERS`, `add_connection` docstring), `docs/specs/rest.md`, `docs/specs/mcp.md`, `skills/queryview/SKILL.md`. Test: `test_rest.py`, `test_mcp_connections.py`.

**Interfaces:** consumes `parse_schema`. Produces `async def api_of(config: RestConfig, timeout: float, fresh: bool = False) -> Schema`, used by every driver method. The mock gains `/openapi.json` for its own API, and `/elsewhere.json` whose server is a second mock on another port.

- [ ] **Step 1:** Write failing tests:
  - connecting with the schema URL alone, then `list_tables`, gives the mock's endpoints, and `/v1/things` pages.
  - a second `list_tables` does not fetch the schema; `test` does; so does one after 10 minutes (patch the clock).
  - a typed **Base URL** wins over the schema's server.
  - a secret with `/elsewhere.json` and no **Base URL** fails with the spec's exact message and the second mock gets no request; without a secret it connects.
  - with that **Base URL** typed, the secret reaches the second mock and not the schema's host.
  - both of these hold for a **Token URL** as for a secret.
  - a schema URL returning HTML gives Task 3's web page message.
  - `add_connection("ag-rest", "rest", {"schema_url": …})` works and is read-only.
- [ ] **Step 2:** Run; expect failures. **Step 3:** Implement; parse in a thread, since a large schema takes time. The credential check runs on every load, as the schema can change after connecting.
- [ ] **Step 4:** Run, lint, types; commit `REST connections: connect with a schema URL`.

### Task 5: Dashboard values

**Files:** Modify `dashboard_params.py`, `dashboard_queries.py`, `docs/specs/dashboard.md`, `docs/user_guide/dashboard_authoring.md`. Test: `test_dashboard_params.py`.

**Interfaces:** `Dialect` gains `url_values: bool = False`; `dialect_of` sets it for `rest`.

- [ ] **Step 1:** Failing test: with `url_values`, `GET /a/{p}?q={p}` and `p = "x&y=1/../é"` gives `GET /a/x%26y%3D1%2F..%2F%C3%A9?q=x%26y%3D1%2F..%2F%C3%A9`. An unchecked dimension and an empty text give an empty value, no quotes. A value of `..` alone in the path is refused by `parse_request`.
- [ ] **Step 2:** Run, see it fail, implement with `urllib.parse.quote(v, safe="")` for every kind and cast, run, commit `Dashboards: values in a REST request`.

### Task 6: The connect form

**Files:** Modify `frontend/src/app/drivers.ts`, `ConnectView.tsx`, `urlState.ts`, `docs/user_guide/connect.md`, `README.md`, `e2e/fixtures.ts` (`seeds.rest()`, `connectRest`). Test: `urlState.test.ts`, `e2e/rest.spec.ts`.

**Interfaces:** `DriverField.type` gains `'textarea'`; `DriverField` gains `hiddenWith?: string`, the key of a field that hides this one when filled. Test ids: `rest-form`, `rest-test`, `rest-connect`, `rest-result`, `rest-<key>`.

- [ ] **Step 1:** Failing tests. Unit: a link never fills `schema_url` or `base_url` (add both to `TYPED`). Browser: connect with a schema URL; connect with a base URL and endpoints; **Endpoints** disappears when **Schema URL** is filled.
- [ ] **Step 2:** Implement: label **REST API**, monogram `RS`, the spec's fields in its order. A hidden field is sent blank.
- [ ] **Step 3:** Run `npm test -w frontend -- urlState`, lint, types and `npx playwright test e2e/rest.spec.ts --trace off`; commit `REST connections: the connect form`.

### Task 7: The Explorer form

**Files:** Create `restRequest.ts`, `RestForm.tsx`. Modify `ExplorerView.tsx`, `render.py`, `docs/user_guide/explorer.md`, `docs/specs/explorer.md`, `docs/specs/render.md`. Test: `restRequest.test.ts`, `test_render.py`, `e2e/rest.spec.ts`.

**Interfaces:**

```ts
export type RestParam = { name: string; in: 'path' | 'query'; type: string; required: boolean
  options: string[] | null; many: 'repeat' | 'comma' | null }
export type RestValues = [name: string, value: string][]
export function buildRequest(query: string, params: RestParam[], values: RestValues): string
export function missing(params: RestParam[], values: RestValues): string[]
export function valuesToUrl(values: RestValues): [string, string][]      // `p.<name>`
export function valuesFromUrl(search: string): RestValues
// RestForm props: { query, params, free: boolean, initial: RestValues, busy, onRun(values) }
// `free`: no schema, so + Add parameter adds a name box and a value box
```

- [ ] **Step 1:** Failing unit tests for `buildRequest`:

```ts
expect(buildRequest('GET /a/?limit=$limit', [search], [['search', 'a&b;é']])).toBe('GET /a/?search=a%26b%3B%C3%A9&limit=$limit')
expect(buildRequest('GET /a/{id}/', [id], [['id', 'x/y']])).toBe('GET /a/x%2Fy/')
expect(buildRequest('GET /a', [tagRepeat], [['tag', 'x, y']])).toBe('GET /a?tag=x&tag=y')
expect(buildRequest('GET /a', [tagComma], [['tag', 'x, y']])).toBe('GET /a?tag=x%2Cy')
expect(buildRequest('GET /a', [search], [['search', '$limit']])).toBe('GET /a?search=%24limit')
```

An empty optional value is left out. URL values round-trip, a repeated name included.
- [ ] **Step 2:** Implement `restRequest.ts`; run the unit tests.
- [ ] **Step 3:** Failing browser tests: an endpoint with no required parameter loads when picked; `/v1/things/{id}` waits, with **Run** disabled, until `id` is filled, then shows one row; adding `search` from the filtered list and **Run** narrows the rows; an enum is a dropdown; **Next** on `/v1/things` at limit 100 goes from item 50 to item 51; a cursor endpoint has **Next** off with the spec's note; reload keeps the values; **Copy** holds the request line; no **Order by**, no where box; a typed endpoint takes a free name and value.
- [ ] **Step 4:** Implement. For `rest`, `ExplorerView` runs `buildRequest(...)`, skips `/api/db/describe` and takes the fields from the result, hides **Order by**, caps the opening limit at `max_limit`, and moves **Next** by arrived rows when `paging` is `offset`. The sidebar heading is **Endpoints**. Changing a parameter and pressing **Run** goes back to the first page.
- [ ] **Step 5:** `render --explorer` on a `rest` connection exits 1 with `--explorer does not work on a REST connection: render a script instead`; test in `test_render.py`.
- [ ] **Step 6:** Run the touched files, lint, types; commit `Explorer: browse a REST endpoint by its parameters`.

### Task 8: Demo movies and finishing

**Files:** Modify `docs/user_guide/connect.md` ("Public APIs to try": the spec's four rows), `pyproject.toml` description. Delete this plan and its spec. Local only: `/demo/rest-*.yaml`, `/demo/out/*.mp4`.

- [ ] **Step 1:** Load `devpowers:demo-recorder`. Start the app on a fresh `DATA_DIR`.
- [ ] **Step 2:** Record the four movies as the spec's table says, 20-45 seconds each, against the live APIs. A failure here is a bug: fix it in the task that owns it, with a test on the mock.
- [ ] **Step 3:** View a contact sheet of each: no error, loading frame or hidden caption.
- [ ] **Step 4:** Add the docs table, delete the plan and spec, run the checker, commit `Docs: public REST APIs to try`, push and watch CI.
- [ ] **Step 5:** Send the user the four MP4s.
