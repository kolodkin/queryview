# Travelling the graph Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A large Neo4j page shows one type at a time: chips pick a label or relationship type, the table lists that type, the graph draws it plus its best-linked neighbours up to 300 nodes, and clicking a node travels to it.

**Architecture:** One pure module, `frontend/src/core/graph/travel.ts`, decides the chips, the opening chip, what the graph draws and what the table lists, from the page alone. `GraphResult` holds the chip, the clicked nodes and the pick, and draws chips, graph, table and a note. The dashboard widget, the Explorer and Scripts all use `GraphResult`, so all three change at once.

**Tech Stack:** React 19, TypeScript, Cytoscape.js, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-12-travelling-the-graph-design.md`

## Global Constraints

- The cap is a fixed 300 nodes; no setting.
- Everything comes from the page already fetched: no new Cypher, no backend change.
- Chips replace the **Node type** drop-down in the dashboard widget; Explorer and Scripts get the same chips.
- Opening chip: **All** when the page's nodes fit under the cap, otherwise the first type in result order.
- The strategy is written once, in `docs/user_guide/graph.md`, section `## Travelling the graph`; other pages link to it.
- Follow the project `vmodel` skill: doc statement and failing test before code; `uv run python scripts/vmodel_check.py --strict` exits 0.
- Example names are invented (`QvPerson`, `KNOWS`), per `AGENTS.md`.

## Review Focus

1. A page holding only relationships (`RETURN r`), whose ends are stubs: the chips are the relationship types; picking one draws its relationships with their stub ends; no label chip exists, so the opening chip over the cap is the first type.
2. A node with several labels: counted under each label chip; a click on it switches to its first label.
3. Clicking a stub node (an end the page lacks): no chip switch, no neighbours added, no error.
4. Paging to a page that lacks the picked chip: falls back to the opening chip, and clicked nodes are forgotten.
5. A label and a relationship type with the same name: two distinct chips (keys `label:X`, `type:X`).

Each line has its test in Task 2 (unit) or Task 3 (browser).

---

### Task 1: The strategy in the user guide, and its failing browser tests

**Files:**
- Create: `docs/user_guide/graph.md`
- Modify: `docs/user_guide/dashboard.md` (section "Graph results" moves out), `docs/user_guide/explorer.md:132`, `docs/user_guide/scripts.md` (`neo4j-graph` bullet), `docs/user_guide/query.md:55`, `README.md:118` (add a `graph.md` line after `explorer.md`)
- Modify: `e2e/neo4j.spec.ts` (markers `user_guide/dashboard/graph-view` → `user_guide/graph/graph-view`; new tests)
- Modify: back-link comments in `frontend/src/core/graph/GraphResult.tsx:4`, `GraphView.tsx:2`, `e2e/neo4j.spec.ts:176` → `docs/user_guide/graph.md`

**Interfaces:**
- Produces (test ids the code must provide): `qv-chips` (the chip bar); one button per chip, `qv-chip-all`, `qv-chip-label-<name>`, `qv-chip-type-<name>`, with `aria-pressed` on the picked one and text `<name> <count>` (`All <count>`); `qv-travel-note` (the line under the graph). Existing ids stay: `qv-graph` (`data-nodes`, `data-edges`, `data-picked`, `data-positions`), `qv-nodes`, `qv-edges`, `qv-details`, `qv-view-*`.

- [ ] **Step 1: Write `docs/user_guide/graph.md`**

Open with one paragraph: a page of Neo4j nodes, relationships or paths is shown as a graph and its table in the dashboard widget, the Explorer and Scripts; link `./dashboard.md`, `./explorer.md`, `./scripts.md`. Then:
- `## Graph results` — moved word for word from `dashboard.md` (its sketch, bullets and `<!-- req: graph-view -->`), with the **Node type** bullets replaced by one line linking to the next section, and the sketch's toolbar line showing chips instead of `Node type [All v]`.
- `## Travelling the graph` with `<!-- req: travel -->`, stating, as bullets: the chips (**All** and each label and relationship type, with counts, in result order, labels first); the opening chip rule; the table lists only the picked type, with its own columns (**All** lists every node and relationship); the graph draws the picked type, then fills with neighbours up to 300 nodes, those linked to the most picked nodes first, and draws every relationship between drawn nodes; a type over 300 draws its first 300 and no neighbours; the note (`QvPerson 412 · neighbours 88 of 1,950`); clicking a node switches to its first label (not from **All**) and adds its neighbours past the cap, kept until a chip is clicked or the page changes; a stub node adds nothing. End with a **Why:** paragraph: the page alone, so it works for any Cypher at no cost to the server; 300 is where the layout turns to rows.
- `## Related docs`.

- [ ] **Step 2: Cut `dashboard.md` to a link**

Replace the "Graph results" section with two lines: a page holding nodes, relationships or paths opens as a graph, see [graph.md](./graph.md). Point `explorer.md`, `scripts.md`, `query.md` links at `./graph.md#graph-results` or `./graph.md#travelling-the-graph`, removing anything they restate.

- [ ] **Step 3: Rewrite the browser tests in `e2e/neo4j.spec.ts`**

- Rename markers to `user_guide/graph/graph-view`.
- Replace "Node type narrows the graph and the table alike" with `// req: user_guide/graph/travel` test "a chip picks what the graph and the table show": on `TRIPLES`, the chip texts, sorted (`MATCH` order is not fixed), equal `["All 9", "KNOWS 2", "QvCompany 2", "QvPerson 3", "WORKS_AT 2"]`; `qv-chip-all` pressed; click `qv-chip-label-QvPerson`: `qv-graph` `data-nodes` `"5"` (3 people + 2 companies as neighbours), table (`qv-view-table`) `qv-nodes thead th` `["labels","name","age"]`, 3 rows, no `qv-edges`; `qv-travel-note` contains `QvPerson 3 · neighbours 2 of 2`; click `qv-chip-type-KNOWS`: `qv-edges` 2 rows, no `qv-nodes`.
- Replace "a large graph is set out in rows" with `// req: user_guide/graph/travel` test "a large page draws 300 nodes, and a click travels": the same 400-ring query; `qv-chip-label-QvBig` pressed (over the cap), `data-nodes` `"300"`, note contains `QvBig 300 of 400`; table `qv-nodes` 400 rows; pick node `"300"` by clicking its table row, then click it in the graph via `data-positions`: `data-nodes` `"301"` (its neighbour `"301"` added), `data-picked` `"300"`.
- In "a relationship without its nodes still draws", assert the chips are `["All 2", "KNOWS 2"]` (Review Focus 1).
- Add the travel test for the Explorer page: open label `QvPerson`, `qv-chips` visible, `qv-chip-all` pressed (3 nodes fit).

- [ ] **Step 4: Run them and see them fail**

Run: `npm run build:e2e -w frontend && npx playwright test e2e/neo4j.spec.ts --trace off --reporter=line`
Expected: the new and rewritten tests FAIL on missing `qv-chips` / `qv-chip-*`; `uv run python scripts/vmodel_check.py --strict` exits 0.

- [ ] **Step 5: Commit**

```bash
git add docs e2e README.md frontend/src/core/graph
git commit -m "Docs and tests: travelling the graph"
```

### Task 2: `travel.ts`, the pure strategy

**Files:**
- Create: `frontend/src/core/graph/travel.ts`, `frontend/src/core/graph/travel.test.ts`
- Modify: `frontend/src/core/graph/graphData.ts` (delete `narrowGraph`), `graphData.test.ts` (delete its `describe('narrowGraph')`)

**Interfaces:**
- Consumes: `Graph`, `GraphNode`, `GraphEdge`, `ElementTable`, `nodeTable`, `edgeTable` from `./graphData`.
- Produces:
  - `export const GRAPH_CAP = 300`
  - `export type Chip = { key: string; name: string; count: number }` — keys `'all'`, `'label:<name>'`, `'type:<name>'`
  - `export function chips(graph: Graph): Chip[]` — `all` first (count = non-stub nodes + relationships), then labels in first-seen node order, then relationship types in first-seen order; counts are non-stub nodes with the label / relationships of the type.
  - `export function openingChip(graph: Graph): string` — `'all'` if non-stub nodes ≤ `GRAPH_CAP`, else the first label chip, else the first type chip.
  - `export type Travel = { drawn: Graph; core: { shown: number; total: number }; neighbours: { shown: number; total: number } }`
  - `export function travel(graph: Graph, chip: string, expanded: ReadonlySet<string>, cap = GRAPH_CAP): Travel`
  - `export function chipTables(graph: Graph, chip: string): { nodes: ElementTable | null; edges: ElementTable | null }` — `all`: both tables of the whole page; a label: nodes with it, `edges: null`; a type: relationships of it, `nodes: null`.
  - `export function travelNote(chip: Chip, t: Travel): string`

- [ ] **Step 1: Write the failing tests in `travel.test.ts`**

Build pages with `extractGraph(rows(...))` as `graphData.test.ts` does. Tests:
- `chips lists all, labels then types, in result order, with counts` — whole page from `graphData.test.ts`: `[{key:'all',count:5},{key:'label:Person',count:2},{key:'label:Company',count:1},{key:'type:KNOWS',count:1},{key:'type:WORKS_AT',count:1}]`.
- `a label and a type of the same name are two chips` (Review Focus 5).
- `a node with two labels counts under both` (Review Focus 2).
- `openingChip is all under the cap, else the first label, else the first type` — use `cap` 2 via a 3-node page for the second; a relationships-only page (stub ends) for the third (Review Focus 1).
- `travel on a label draws it, then neighbours most linked first, up to the cap` — a star: `Person` p1..p3, `Company` c1 linked to all three, c2 linked to p1 only, c3 linked to p2 only; `travel(g,'label:Person',new Set(),5)`: drawn ids `p1,p2,p3,c1,c2` (c1 first: 3 links; c2 before c3: result order), `core {3,3}`, `neighbours {2,3}`; drawn edges are exactly those between drawn nodes.
- `a type over the cap draws its first nodes and no neighbours` — 4 `Person` p1..p4, each linked to c1, cap 3: drawn `p1,p2,p3`, `core {shown:3,total:4}`, `neighbours {shown:0,total:0}` (over the cap, neighbours are not counted).
- `a relationship type draws its relationships and their ends` — `type:KNOWS` draws n1, n2 and r1.
- `an expanded node adds its neighbours past the cap` — the star above with cap 4 draws `p1,p2,p3,c1`; with `expanded={'p1'}` it also draws `c2` (5 nodes, past the cap), `neighbours {shown:2,total:3}`.
- `an expanded stub or unknown id adds nothing` (Review Focus 3).
- `all under the cap draws the whole page`.
- `chipTables: a label lists only its nodes with its own columns; a type only its relationships`.
- `travelNote` — `'Person 3 · neighbours 2 of 3'`; over the cap `'Person 3 of 4'`; all: `'All 5'`.

- [ ] **Step 2: Run and see them fail**

Run: `npm test -w frontend -- travel`
Expected: FAIL, `travel.ts` not found.

- [ ] **Step 3: Implement `travel.ts`**

Core nodes: a label → non-stub nodes with it, in page order; a type → the ends of its relationships, in relationship order, deduplicated; `all` → non-stub nodes. If core > cap, keep the first `cap` and no neighbours. Otherwise score each node adjacent to a core node by the number of distinct core nodes it links to, sort by score descending then page order, and fill up to `cap`. Then add every neighbour of each `expanded` id that is drawn and not a stub. Drawn edges: every page relationship whose both ends are drawn (for a type chip its own relationships are always among them). Leading comment: one line naming `docs/user_guide/graph.md`, "Travelling the graph".

- [ ] **Step 4: Delete `narrowGraph` and its tests; run**

Run: `npm test -w frontend && (cd frontend && npx tsc -b)`
Expected: PASS; `tsc -b` fails only on `SelectView.tsx` still importing `narrowGraph` — fixed in Task 3 (do not commit a broken build: fold this deletion into Task 3's commit if executing inline).

- [ ] **Step 5: Commit**

```bash
git add frontend/src/core/graph
git commit -m "travel.ts: chips, neighbours up to a cap, clicked nodes"
```

### Task 3: Chips, note and travelling in `GraphResult`

**Files:**
- Modify: `frontend/src/core/graph/GraphResult.tsx`, `frontend/src/core/graph/GraphView.tsx` (`COSE_MAX_NODES` → `GRAPH_CAP` from `./travel`), `frontend/src/core/widgets/SelectView.tsx` (drop `nodeType`, `label`, the **Node type** `<select>`, `narrowGraph`; pass `graph` straight to `GraphResult`)

**Interfaces:**
- Consumes: everything Task 2 produces; test ids from Task 1.
- Produces: `GraphResult({ graph, view, dimmed })` unchanged in props.

- [ ] **Step 1: State in `GraphResult`**

`chosen: string` (initially `openingChip(graph)`), `expanded: { graph: Graph; ids: Set<string> }` and the existing `Picked`, both forgotten when `graph` changes (compare identity, as `Picked` does). The chip in use is `chosen` when `chips(graph)` has it, else `openingChip(graph)` (Review Focus 4). Memoize `travel(...)` and `chipTables(...)` (the latter only when the view shows a table).

- [ ] **Step 2: Render**

A `qv-chips` bar above the panes, styled like `ViewButtons` (buttons, `aria-pressed`, text `name count` with `toLocaleString()` counts). Clicking a chip sets it and clears `expanded`. `GraphView` gets `travel.drawn`; `qv-travel-note` under the graph pane shows `travelNote`. Tables come from `chipTables`.

- [ ] **Step 3: Click to travel**

`GraphView`'s `onPick(id)`: set the pick; if `id` is a non-stub node, add it to `expanded` and, unless the chip is `all`, switch the chip to `label:<its first label>` without clearing `expanded`. A table row pick only sets the pick.

- [ ] **Step 4: Run every suite**

Run: `npm test -w frontend && (cd frontend && npx tsc -b && npx eslint src) && npm run build:e2e -w frontend && npx playwright test e2e/neo4j.spec.ts e2e/explorer.spec.ts e2e/scripts.spec.ts e2e/widgets.spec.ts e2e/acceptance.spec.ts --trace off --reporter=line && uv run python scripts/vmodel_check.py --strict && uv run pre-commit run --all-files`
Expected: all PASS.

- [ ] **Step 5: Commit, remove the spec and this plan, push**

```bash
git rm docs/superpowers/specs/2026-12-12-travelling-the-graph-design.md docs/superpowers/plans/2026-12-12-travelling-the-graph.md
git add -A frontend
git commit -m "Travel the graph: chips, neighbours up to 300, click to travel"
git push -u origin claude/happy-goldberg-9pttar
```
