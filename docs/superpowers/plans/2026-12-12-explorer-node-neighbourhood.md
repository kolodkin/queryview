# Explorer: a node's neighbourhood — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On a Neo4j label page, the Explorer's graph starts empty and draws a picked
node with its relationships, fetched from Neo4j; clicking a drawn node adds its own.
Every side-by-side view puts the table on the left.

**Architecture:** The Explorer keeps the rows of every neighbourhood fetched so far
(one `QueryRows`, data appended) and turns them into a graph with the existing
`extractGraph`, which already keeps each id once. `GraphResult` gains an "around" mode:
it draws a graph it is given, hides the chips, and reports a picked or clicked node
through a callback; it never fetches (`src/core` rule).

**Tech Stack:** React 19 + TypeScript (frontend/), Cytoscape, Playwright e2e, the
existing `/api/db/query` endpoint with dashboard `params`/`values`.

**Spec:** `docs/superpowers/specs/2026-12-12-explorer-node-neighbourhood-design.md`

## Global Constraints

- No backend change and no new endpoint.
- The neighbourhood query is limited to 300 rows (`AROUND_LIMIT = 300`).
- The node id reaches the query as a `{id:literal}` parameter (`params: [{ name: 'id' }]`,
  `values: { id }`), never pasted into the Cypher text.
- `src/core` never fetches; the fetch lives in `src/app/ExplorerView.tsx`.
- Scripts and query results keep their behaviour; only the side-by-side order changes there.
- e2e files are not prettier-formatted: never run prettier on `e2e/`.
- Run `npx tsc -b` (not `--noEmit`) before e2e: a failed build leaves the old bundle.

## Review Focus

1. A node with no relationships (OPTIONAL MATCH gives `r`, `m` null): the node alone is drawn, no error.
2. Picking a second row on the same page: the drawing keeps the first node's neighbourhood and adds the second's.
3. Changing label, page or connection: the drawing is cleared; a slow answer for the old page never lands on the new one.
4. A fetch that fails (Neo4j down): the error shows under the graph, the table stays usable.
5. A node with more than 300 relationships: the first 300 are drawn and the note says there may be more.

---

### Task 1: Docs and failing browser tests

**Files:**
- Modify: `docs/user_guide/graph.md` (new section, side-by-side order)
- Modify: `docs/user_guide/explorer.md` (the `neo4j-graph` lines near 128)
- Modify: `e2e/neo4j.spec.ts`

**Interfaces:**
- Produces: req ID `user_guide/graph/neighbourhood`; testids `qv-graph-empty` (the empty
  pane's text) and the existing `qv-graph`, `qv-nodes`, `qv-travel-note`, `qv-details`.

- [ ] **Step 1: Write the doc.** In `graph.md`, add `## A node's neighbourhood` with
  `<!-- req: neighbourhood -->`, after "Travelling the graph", saying:
  - In the Explorer, a label page lists its nodes; the graph is empty until a row is picked.
  - Picking a row draws that node, its relationships and the nodes at their other end,
    fetched from Neo4j, up to 300 relationships; with 300 the note says there may be more.
  - Clicking a drawn node adds its relationships the same way; picking another row adds
    that node's. The drawing clears when the label, the page or the connection changes.
  - No chips: a label page holds one label.
  - A failed fetch shows its error under the graph.
  - **Why:** a label page holds no relationships, so drawing it alone draws unlinked dots.

  In "Graph results", say **Side by side** puts the table on the left and the graph on the
  right (fix the sketch if it shows otherwise). In `explorer.md`, replace "opens as a graph
  beside its table, one chip at a time" with one line linking `./graph.md#a-nodes-neighbourhood`.
  Back-link comments quote headings word for word: grep for any you rename.

- [ ] **Step 2: Write the failing tests** in `e2e/neo4j.spec.ts`, `// req: user_guide/graph/neighbourhood`.
  Seed: Ada KNOWS Ben, Ben KNOWS Chloe, Ada/Ben WORKS_AT Northwind Labs, Chloe WORKS_AT Blue Harbor, Labs MAKES Atlas.

```ts
test("the Explorer draws a picked node's neighbourhood", async ({ page, seeds, baseURL }) => {
  await seeds.graph();
  await connectNeo4j(page);
  await page.getByTestId("nav-explorer").click();
  await tableRow(page, "QvPerson").click();
  const [graph, nodes] = [page.getByTestId("qv-graph"), page.getByTestId("qv-nodes")];
  await expect(page.getByTestId("qv-graph-empty")).toBeVisible();
  await expect(graph).toHaveCount(0);
  await expect(page.getByTestId("qv-chips")).toHaveCount(0);
  // The table is on the left.
  const [t, g] = [await nodes.boundingBox(), await page.getByTestId("qv-graph-empty").boundingBox()];
  expect(t!.x).toBeLessThan(g!.x);

  await nodes.locator("tbody tr", { hasText: "Ada" }).click();
  await expect(graph).toHaveAttribute("data-nodes", "3"); // Ada, Ben, Northwind Labs
  await expect(graph).toHaveAttribute("data-edges", "2");
  await expect(page.getByTestId("qv-details")).toContainText("Ada");

  // Clicking Ben adds his: Chloe and the KNOWS between them.
  await clickElement(page, page.locator("body"), baseURL!, "MATCH (p:QvPerson {name: 'Ben'}) RETURN elementId(p)");
  await expect(graph).toHaveAttribute("data-nodes", "4");
  await expect(graph).toHaveAttribute("data-edges", "4");

  // Picking another row adds that node's: Chloe brings Blue Harbor.
  await nodes.locator("tbody tr", { hasText: "Chloe" }).click();
  await expect(graph).toHaveAttribute("data-nodes", "5");

  // Another label clears it.
  await tableRow(page, "QvCompany").click();
  await expect(page.getByTestId("qv-graph-empty")).toBeVisible();
});

test("a node without relationships is drawn alone", async ({ page, seeds }) => {
  await seeds.graph(); // also drops any QvTmp left from before
  await connectNeo4j(page);
  await page.getByTestId("nav-scripts").click();
  await page.getByTestId("scripts-input").fill("CREATE (:QvTmp {name: 'Loner'})");
  await page.getByTestId("scripts-run-all").click();
  await page.getByTestId("nav-explorer").click();
  await tableRow(page, "QvTmp").click();
  await page.getByTestId("qv-nodes").locator("tbody tr", { hasText: "Loner" }).click();
  const graph = page.getByTestId("qv-graph");
  await expect(graph).toHaveAttribute("data-nodes", "1");
  await expect(graph).toHaveAttribute("data-edges", "0");
  await expect(page.getByTestId("qv-around-error")).toHaveCount(0);
});
```

  `clickElement` takes a `FrameLocator`; widen its parameter to `Page | FrameLocator`
  (both have `getByTestId`) rather than passing `page.locator("body")`. If the Explorer's
  label list was loaded before the script ran, refresh it before picking QvTmp. Update the existing test "the Explorer shows a
  label's nodes as a graph beside their table": it now expects the empty pane, not
  `data-nodes "3"` nor `qv-chip-all`.

- [ ] **Step 3: Build and run to see them fail.**
  Run: `npm run build:e2e -w frontend && E2E_GIT_REMOTE=git://127.0.0.1:9418/queryview.git npx playwright test e2e/neo4j.spec.ts --trace off --retries 0`
  Expected: the new tests FAIL on `qv-graph-empty` (start Neo4j first: `claudeai/run.sh --neo4j --git-daemon`).
  `neo4j.spec.ts` runs serially, so later tests are skipped.

- [ ] **Step 4: Commit** docs and tests: `git commit -m "Docs and tests: a node's neighbourhood in the Explorer"`.

### Task 2: GraphResult's around mode and the side-by-side order

**Files:**
- Modify: `frontend/src/core/graph/GraphResult.tsx`
- Modify: `frontend/src/core/index.ts` (export `extractGraph` again only if Task 3 needs it from `../core`)

**Interfaces:**
- Produces, on both `GraphResult` and `GraphPanel`, three optional props:
  - `around?: Graph | null` — when the prop is present (even `null`), the graph pane draws
    `around` (or, when null, `<p data-testid="qv-graph-empty">Pick a row to draw its node and relationships.</p>`
    in a box the size of the graph), chips are not shown, `travel()` is not used and its
    note is replaced by `aroundNote`.
  - `onExplore?: (id: string) => void` — called with a node id when a node row is picked
    in the table or a non-stub node is clicked in the graph (relationship ids only pick).
  - `aroundNote?: string | null` — shown in `qv-travel-note` (the cap note or the error,
    error text in `text-red-300` with `data-testid="qv-around-error"`).
- **Side by side:** the table pane renders first (left), the graph pane second (right),
  for every caller.

- [ ] **Step 1:** Swap the two panes in the `view === 'both'` branch.
- [ ] **Step 2:** Add the three props. In around mode `pickRow` and `pickDrawn` still set
  the pick (details below), then call `onExplore(id)` for a node id. Keep the default mode
  byte-for-byte as it is.
- [ ] **Step 3:** `npx tsc -b && npx eslint src && npm test` in `frontend/`. Expected: clean, all unit tests pass.
- [ ] **Step 4: Commit** `"GraphResult: draw a given graph around picked nodes; table left in side by side"`.

### Task 3: The Explorer fetches the neighbourhood

**Files:**
- Modify: `frontend/src/app/ExplorerView.tsx`

**Interfaces:**
- Consumes: Task 2's `around`, `onExplore`, `aroundNote` on `GraphPanel`; `extractGraph` from core.

- [ ] **Step 1:** State `aroundRows: QueryRows | null` and `aroundNote: string | null`;
  clear both whenever `result` changes (new label, page, connection). Memoize
  `around = aroundRows ? extractGraph(aroundRows) : null` on `[aroundRows]`.
- [ ] **Step 2:** `explore(id)`: skip an id already fetched (keep a Set per page); POST
  `/api/db/query` with:

```ts
{
  query: "MATCH (n) WHERE elementId(n) = {id:literal} OPTIONAL MATCH (n)-[r]-(m) RETURN n, r, m",
  limit: AROUND_LIMIT, offset: 0, params: [{ name: 'id' }], values: { id },
}
```

  Append the answer's `data` to `aroundRows` (same `meta`). Drop an answer whose page is
  no longer current (a sequence number, as `runQuery` uses `runSeq`). With `data.length === AROUND_LIMIT`
  set the note `"300 relationships shown; there may be more"`; on `ok: false` or a thrown
  error set the note to the message.
- [ ] **Step 3:** Pass `around`, `onExplore={explore}`, `aroundNote` to the `GraphPanel`.
- [ ] **Step 4:** Run Task 1's command. Expected: all of `neo4j.spec.ts` passes. Then
  `npx playwright test e2e/explorer.spec.ts e2e/scripts.spec.ts e2e/widgets.spec.ts e2e/dashboard.spec.ts e2e/acceptance.spec.ts --trace off`,
  `uv run python scripts/vmodel_check.py --strict` (exit 0) and `uv run pre-commit run --all-files`.
- [ ] **Step 5: Commit** `"Explorer: picking a node draws its neighbourhood, fetched from Neo4j"`.
