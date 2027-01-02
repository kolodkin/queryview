// Neo4j: Cypher through the same pages SQL uses, and the select view's graph.
// Neo4j Community has a single user database, so every worker shares the graph
// `seeds.graph()` creates: tests only read it, and one that writes uses a label
// of its own.
import { readFileSync } from "node:fs";
import type { FrameLocator, Locator, Page, Request, Route } from "@playwright/test";
import {
  NEO_HOST,
  NEO_PASSWORD,
  NEO_PORT,
  NEO_USER,
  armRemote,
  executeSql,
  expect,
  holdRoute,
  mcpCall,
  openConnect,
  openDashboard,
  openNewQuery,
  sessionId,
  startNewConnection,
  tableRow,
  test,
  uid,
} from "./fixtures";

// req: connect, add, form
test("connects to Neo4j and picks the database", async ({ page, seeds, shot }) => {
  await seeds.graph();
  await openConnect(page);
  await startNewConnection(page, "neo4j");
  await expect(page.getByTestId("neo4j-form")).toBeVisible();
  await page.getByTestId("neo-test").click();
  await expect(page.getByTestId("neo-result")).toContainText("RETURN 1 returned 1");
  await shot("neo4j form tested");

  await page.getByTestId("neo-connect").click();
  const picker = page.getByTestId("db-picker");
  await expect(picker.locator('[data-db="neo4j"]')).toBeVisible();
  await expect(picker.locator('[data-db="system"]')).toHaveCount(0);
  await picker.locator('[data-db="neo4j"]').click();
  await expect(page.getByTestId("connection-status")).toContainText("· neo4j");
});

// req: query, cypher, columns
// req: query, cypher, paging
test("runs Cypher as written and pages it", async ({ neo4jPage: page, shot }) => {
  const frame = await openNewQuery(page);
  await executeSql(page, "MATCH (p:QvPerson) RETURN p.name ORDER BY p.name");

  // No alias needed: the column is named as Cypher names it.
  const output = frame.getByTestId("qv-results");
  await expect(output.locator("thead th")).toContainText(["p.name"]);
  await expect(output.locator("tbody tr")).toContainText(["Ada", "Ben", "Chloe"]);

  await frame.getByTestId("qv-limit").fill("2");
  await frame.getByTestId("qv-limit").press("Enter");
  await expect(output.locator("tbody tr")).toContainText(["Ada", "Ben"]);
  await expect(output.locator("tbody tr")).toHaveCount(2);
  await frame.getByTestId("qv-next").click();
  await expect(output.locator("tbody tr")).toContainText(["Chloe"]);
  await expect(output.locator("tbody tr")).toHaveCount(1);
  await shot("neo4j second page");
  // Past the last row: an empty page, not an error.
  await frame.getByTestId("qv-next").click();
  await expect(output.locator("tbody tr")).toHaveCount(0);
  await expect(frame.getByTestId("qv-error")).toHaveCount(0);
});

// req: query, cypher, read only
test("a query cannot write", async ({ neo4jPage: page }) => {
  const frame = await openNewQuery(page);
  await executeSql(page, "CREATE (:QvTmp)");
  await expect(frame.getByTestId("qv-error")).toContainText("read access mode");
});

// req: explorer, neo4j, labels
// req: explorer, neo4j, nodes
test("the Explorer lists labels with node counts", async ({ neo4jPage: page, shot }) => {
  await page.getByTestId("nav-explorer").click();
  for (const [label, count] of [["QvPerson", 3], ["QvCompany", 2], ["QvProduct", 1]] as const) {
    await expect(tableRow(page, label).getByTestId("explorer-table-meta")).toHaveText(`${count} rows`);
  }
  await tableRow(page, "QvPerson").click();
  const nodes = page.getByTestId("qv-nodes");
  await expect(nodes.locator("tbody tr")).toHaveCount(3);
  await expect(nodes).toContainText("Ada");
  await shot("neo4j explorer label");
});

// req: explorer, where, cypher
test("Where filters a label's nodes in Cypher", async ({ neo4jPage: page, shot }) => {
  await tableRow(page, "QvPerson").click();
  const rows = page.getByTestId("qv-nodes").locator("tbody tr");
  await expect(rows).toHaveCount(3);
  await page.getByTestId("explorer-where").fill("n.age > 30");
  await page.getByTestId("explorer-where").press("Enter");
  await expect(rows).toHaveCount(2);
  await rows.filter({ hasText: "Ben" }).click();
  await expect(page.getByTestId("qv-graph")).toHaveAttribute("data-nodes", "4"); // Chloe too, filtered or not
  await shot("neo4j explorer where");
});

// req: explorer, neo4j, graph
// req: graph, neighbourhood, empty
// req: graph, neighbourhood, pick
// req: graph, neighbourhood, loading
// req: graph, neighbourhood, reload
// req: graph, neighbourhood, replace
// req: graph, neighbourhood, add
// req: graph, neighbourhood, aggregate
// req: graph, neighbourhood, aggregate, table
// req: graph, neighbourhood, clear
// req: graph, zoom, fit
// req: graph, zoom, speed
// req: graph, legend
// req: graph, legend, toggle
test("the Explorer draws a picked node's neighbourhood", async ({ neo4jPage: page, baseURL, shot }) => {
  await page.getByTestId("nav-explorer").click();
  await tableRow(page, "QvPerson").click();
  const [graph, nodes, empty] = [page.getByTestId("qv-graph"), page.getByTestId("qv-nodes"), page.getByTestId("qv-graph-empty")];
  await expect(page.getByTestId("qv-view-both")).toHaveAttribute("aria-pressed", "true");
  await expect(empty).toBeVisible();
  await expect(graph).toHaveCount(0);
  await expect(page.getByTestId("qv-chips")).toHaveCount(0);
  await expect(page.getByTestId("explorer-output")).toHaveCount(0);
  // The table is on the left.
  const [t, g] = [await nodes.boundingBox(), await empty.boundingBox()];
  expect(t!.x).toBeLessThan(g!.x);
  await shot("neo4j explorer: a label page, graph empty");

  // While the fetch runs, the graph says so.
  const slow = (route: Route) =>
    route.request().postData()?.includes("elementId") ? new Promise((r) => setTimeout(r, 1000)).then(() => route.continue()) : route.continue();
  await page.route("**/api/db/query", slow);
  await nodes.locator("tbody tr", { hasText: "Ada" }).click();
  await expect(empty).toHaveText("Loading…");
  await expect(graph).toHaveAttribute("data-nodes", "3"); // Ada, Ben, Northwind Labs
  await page.unroute("**/api/db/query", slow);
  await expect(graph).toHaveAttribute("data-edges", "2");
  await expect(page.getByTestId("qv-details")).toContainText("Ada");
  const [legend, legendSwitch] = [page.getByTestId("qv-graph-legend"), page.getByTestId("qv-legend-toggle")];
  await expect(legend.locator("li")).toHaveText(["QvCompany", "QvPerson"]);
  await expect(legendSwitch).toHaveAttribute("aria-checked", "true");
  await shot("neo4j explorer: Ada's neighbourhood");
  await legendSwitch.click();
  await expect(legend).toHaveCount(0);
  // It stays hidden after a change of view.
  await page.getByTestId("qv-view-graph").click();
  await expect(legendSwitch).toHaveAttribute("aria-checked", "false");
  await expect(legend).toHaveCount(0);
  await page.getByTestId("qv-view-both").click();
  await legendSwitch.click();
  await expect(legend).toBeVisible();

  // Fit brings a zoomed drawing back to where it was placed.
  const zoom = async () => Number(await graph.getAttribute("data-zoom"));
  await page.getByTestId("qv-graph-fit").click(); // the legend is back, and a fit keeps clear of it
  const placed = await zoom();
  await graph.click({ position: { x: 3, y: 3 } }); // scrolling zooms a focused graph only
  await page.mouse.wheel(0, -100); // a mouse notch
  await expect.poll(zoom).toBeCloseTo(placed * 1.15, 2);
  for (let i = 0; i < 10; i++) await page.mouse.wheel(0, -10); // as far on a trackpad
  await expect.poll(zoom).toBeCloseTo(placed * 1.32, 2);
  await page.getByTestId("qv-graph-fit").click();
  await expect.poll(zoom).toBeCloseTo(placed, 2);

  // With the switch off, clicking Ada, whom the drawing is of, fetches nothing.
  const aggregate = page.getByTestId("qv-aggregate");
  await expect(aggregate).toHaveText("Aggregate view");
  await expect(aggregate).toHaveAttribute("aria-checked", "false");
  let asks = 0;
  const count = (r: Request) => void (r.postData()?.includes("elementId") && asks++);
  page.on("request", count);
  await clickElement(page, page, baseURL!, "MATCH (p:QvPerson {name: 'Ada'}) RETURN elementId(p)");
  await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
  expect(asks).toBe(0);
  page.off("request", count);

  // Clicking Ben draws his in place of Ada's: Chloe comes, Ada's WORKS_AT goes.
  await clickElement(page, page, baseURL!, "MATCH (p:QvPerson {name: 'Ben'}) RETURN elementId(p)");
  await expect(graph).toHaveAttribute("data-nodes", "4");
  await expect(graph).toHaveAttribute("data-edges", "3");

  // With it on, clicking Ada adds hers: her WORKS_AT is back.
  await aggregate.click();
  await expect(aggregate).toHaveAttribute("aria-checked", "true");
  await clickElement(page, page, baseURL!, "MATCH (p:QvPerson {name: 'Ada'}) RETURN elementId(p)");
  await expect(graph).toHaveAttribute("data-edges", "4");

  // Picking another row adds that node's too: Chloe brings Blue Harbor.
  const release = await holdRoute(page, "**/api/db/query");
  await nodes.locator("tbody tr", { hasText: "Chloe" }).click();
  // The drawing stays meanwhile, and the cover takes its clicks.
  await expect(page.getByTestId("qv-graph-busy")).toBeVisible();
  await expect(graph).toHaveAttribute("data-nodes", "4");
  await expect(graph.click({ trial: true, timeout: 200 })).rejects.toThrow("qv-graph-busy");
  await expect(page.getByTestId("qv-graph-busy")).toHaveCSS("opacity", "1"); // faded in
  await shot("neo4j explorer: a later pick loading");
  release();
  await expect(graph).toHaveAttribute("data-nodes", "5");
  await expect(page.getByTestId("qv-graph-busy")).toHaveCount(0);
  await shot("neo4j explorer: walked out from Ada");

  // The views still switch. In the table alone the switch is off limits, and a pick still adds.
  await page.getByTestId("qv-view-table").click();
  await expect(graph).toHaveCount(0);
  await expect(nodes.locator("tbody tr")).toHaveCount(3);
  await expect(aggregate).toBeDisabled();
  await nodes.locator("tbody tr", { hasText: "Ada" }).click();
  await page.getByTestId("qv-view-both").click();
  await expect(aggregate).toBeEnabled();
  await expect(graph).toHaveAttribute("data-nodes", "5");

  // Another label clears it.
  await tableRow(page, "QvCompany").click();
  await expect(empty).toBeVisible();
});

// req: explorer, agent, graph, neo4j
test("an agent opens a label on a node's graph", async ({ neo4jPage: page, baseURL }) => {
  const session_id = await armRemote(page);
  const found = await mcpCall(baseURL!, "run_query", { session_id, query: "MATCH (n:QvPerson {name: 'Ada'}) RETURN elementId(n) AS id" });
  const [[row]] = found.rows as string[][];
  const open = (args: object) => mcpCall(baseURL!, "open_explorer", { session_id, ...args });
  expect(await open({ table: "QvPerson", view: "graph", row })).toMatchObject({ ok: true });
  await expect(page.getByTestId("qv-view-graph")).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByTestId("qv-graph")).toHaveAttribute("data-nodes", "3"); // Ada, Ben, Northwind Labs
  await expect(page.getByTestId("qv-details")).toContainText("Ada");
  // Ada is no company.
  expect(await open({ table: "QvCompany", row })).toMatchObject({ ok: false, message: `no node "${row}" in QvCompany` });
});

// req: graph, neighbourhood, newest
// req: graph, neighbourhood, replace
test("the graph is ready once the newest pick is drawn", async ({ neo4jPage: page }) => {
  await page.getByTestId("nav-explorer").click();
  await tableRow(page, "QvPerson").click();
  const [graph, rows] = [page.getByTestId("qv-graph"), page.getByTestId("qv-nodes").locator("tbody tr")];
  await expect(rows).toHaveCount(3); // the page's own query is done
  // The first pick's answer is held; the second's is not.
  const held: Route[] = [];
  await page.route("**/api/db/query", (route) => (held.length ? route.continue() : void held.push(route)));
  await rows.filter({ hasText: "Ben" }).click();
  await expect.poll(() => held.length).toBe(1);
  await rows.filter({ hasText: "Ada" }).click();
  await expect(graph).toHaveAttribute("data-nodes", "3"); // Ada, Ben, Northwind Labs
  await expect(page.getByTestId("qv-graph-busy")).toHaveCount(0);
  // The older answer changes nothing.
  await Promise.all([page.waitForResponse("**/api/db/query"), held[0].continue()]);
  await expect(graph).toHaveAttribute("data-nodes", "3");
});

// req: graph, view, stay
// req: graph, view, steady
// req: graph, view, rearrange
// req: graph, zoom, fit, clear
// req: graph, neighbourhood, color
test("a click that adds keeps the drawn nodes in place, and their colors; Rearrange lays out afresh", async ({ neo4jPage: page, baseURL, shot }) => {
  await page.getByTestId("nav-explorer").click();
  await tableRow(page, "QvProduct").click();
  const graph = page.getByTestId("qv-graph");
  await page.getByTestId("qv-aggregate").click();
  await page.getByTestId("qv-nodes").locator("tbody tr", { hasText: "Atlas" }).click();
  const made = "MATCH (p:QvProduct {name: 'Atlas'})<-[:MAKES]-(c) RETURN elementId(p), elementId(c)";
  const ends = await firstRow(page, baseURL!, made);
  const color = page.getByTestId("qv-graph-legend").locator("li", { hasText: "QvProduct" }).locator("span").first();
  const look = async (drawn: number) => ({
    span: await span(graph, drawn, ends),
    color: await color.evaluate((e) => e.style.background),
  });
  const before = await look(3);
  // Redrawn on the same canvas: a new one is blank for a moment.
  await graph.locator("canvas").first().evaluate((c) => (c.dataset.kept = "yes"));
  const zooms = await graph.evaluateHandle((g) => {
    const seen = [Number(g.dataset.zoom)];
    new MutationObserver(() => seen.push(Number(g.dataset.zoom))).observe(g, { attributeFilter: ["data-zoom"] });
    return seen;
  });
  // Northwind Labs brings Ada and Ben: QvPerson sorts before QvProduct.
  await clickElement(page, page, baseURL!, "MATCH (c:QvCompany {name: 'Northwind Labs'}) RETURN elementId(c)");
  expect(await look(7)).toEqual(before);
  await expect(graph.locator("canvas[data-kept]")).toHaveCount(1);
  // The view never zooms in on the way.
  const steps = (await zooms.jsonValue()).map((z, i, all) => (i ? all[i - 1] - z : 0));
  expect(Math.min(...steps)).toBeGreaterThan(-0.001);

  // Rearrange lays them all out afresh, and brings a zoomed drawing back into view.
  await graph.click({ position: { x: 3, y: 3 } });
  await page.mouse.wheel(0, -500);
  await expect.poll(async () => Number(await graph.getAttribute("data-zoom"))).toBeGreaterThan(1);
  await page.getByTestId("qv-graph-rearrange").click();
  await expect.poll(async () => Number(await graph.getAttribute("data-zoom"))).toBeLessThanOrEqual(1);
  const after = await look(7);
  expect(after.span).not.toEqual(before.span);
  expect(after.color).toBe(before.color);
  await shot("neo4j explorer: rearranged");

  // However they land, none is under the buttons or the legend.
  const [box, legend] = [(await graph.boundingBox())!, (await page.getByTestId("qv-graph-legend").boundingBox())!];
  for (let i = 0; i < 15; i++) {
    await page.getByTestId("qv-graph-rearrange").click();
    const at: { x: number; y: number }[] = Object.values(JSON.parse((await graph.getAttribute("data-positions"))!));
    expect(at.filter((p) => box.x + p.x > legend.x && box.y + p.y < legend.y + legend.height)).toEqual([]);
  }

  // A click that replaces the drawing leaves those that remain too: Ada and Northwind Labs stay, Atlas goes.
  const works = "MATCH (p:QvPerson {name: 'Ada'})-[:WORKS_AT]->(c) RETURN elementId(p), elementId(c)";
  const stay = await firstRow(page, baseURL!, works);
  const apart = await span(graph, 7, stay);
  await page.getByTestId("qv-aggregate").click();
  await clickElement(page, page, baseURL!, works);
  expect(await span(graph, 5, stay)).toEqual(apart);
});

// req: graph, neighbourhood, aggregate
// req: graph, neighbourhood, cap
// req: graph, neighbourhood, failed
test("picks on one label page add up, keep the cap note, and show a failed fetch", async ({ neo4jPage: page, baseURL }) => {
  await page.getByTestId("nav-scripts").click();
  await page.getByTestId("scripts-input").fill(
    "MATCH (n:QvTmp) DETACH DELETE n;\n" + // a retry's leftovers
      "CREATE (:QvTmp {name: 'Loner'}), (:QvTmp {name: 'Linked'})-[:KNOWS]->(:QvTmp {name: 'Friend'});\n" +
      "CREATE (h:QvTmp {name: 'Hub'}) WITH h UNWIND range(1, 301) AS i CREATE (h)-[:KNOWS]->(:QvTmp {name: 'Spoke ' + i})",
  );
  await page.getByTestId("scripts-run-all").click();
  await expect(page.getByTestId("scripts-status")).toContainText("3 statements");
  await expect(page.getByTestId("scripts-error")).toHaveCount(0);
  await page.getByTestId("nav-explorer").click();
  await tableRow(page, "QvTmp").click();
  const [graph, rows] = [page.getByTestId("qv-graph"), page.getByTestId("qv-nodes").locator("tbody tr")];
  const note = page.getByTestId("qv-travel-note");
  await page.getByTestId("qv-aggregate").click();

  await rows.filter({ hasText: "Linked" }).click();
  await expect(graph).toHaveAttribute("data-nodes", "2");
  await expect(graph).toHaveAttribute("data-edges", "1");

  // Friend's one relationship is drawn already: the drawing stays as it is.
  await graph.locator("canvas").first().evaluate((c) => (c.dataset.kept = "yes"));
  const answered = page.waitForResponse((r) => r.request().postData()?.includes("elementId") ?? false);
  await clickElement(page, page, baseURL!, "MATCH (p:QvTmp {name: 'Friend'}) RETURN elementId(p)");
  await answered;
  await expect(page.getByTestId("qv-details")).toContainText("Friend");
  await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
  await expect(graph.locator("canvas[data-kept]")).toHaveCount(1);

  // A node without relationships adds itself, and keeps what is drawn.
  await rows.filter({ hasText: "Loner" }).click();
  await expect(graph).toHaveAttribute("data-nodes", "3");
  await expect(graph).toHaveAttribute("data-edges", "1");

  // 301 relationships: the first 300 are drawn, and the note says so.
  await rows.filter({ hasText: "Hub" }).click();
  await expect(graph).toHaveAttribute("data-edges", "301");
  await expect(note).toContainText("there may be more");

  // A failed fetch shows its error; the table stays, and the drawing too, though the pick would replace it.
  await page.getByTestId("qv-aggregate").click();
  await page.route("**/api/db/query", async (route) => {
    if (route.request().postData()?.includes("elementId")) await route.fulfill({ json: { ok: false, message: "Neo4j is away" } });
    else await route.continue();
  });
  const spokes = rows.filter({ hasText: "Spoke" });
  await spokes.nth(0).click();
  await expect(page.getByTestId("qv-around-error")).toContainText("Neo4j is away");
  await expect(rows.filter({ hasText: "Hub" })).toBeVisible();
  await expect(graph).toHaveAttribute("data-edges", "301");
  await page.getByTestId("qv-aggregate").click();
  await page.unroute("**/api/db/query");

  // The next fetch clears the error; the cap note stays, the Hub's drawing is still cut.
  await spokes.nth(1).click();
  await expect(page.getByTestId("qv-around-error")).toHaveCount(0);
  await expect(note).toContainText("there may be more");
});

// req: scripts, neo4j, graph
// req: graph, explorer
test("a script's nodes and relationships show as a graph beside their table", async ({ neo4jPage: page, shot }) => {
  await page.getByTestId("nav-scripts").click();
  await page.getByTestId("scripts-input").fill("MATCH (p:QvPerson)-[r:KNOWS]->(q) RETURN p, r, q");
  await page.getByTestId("scripts-run-all").click();
  await expect(page.getByTestId("qv-view-both")).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByTestId("qv-graph")).toHaveAttribute("data-edges", "2");
  await expect(page.getByTestId("qv-edges").locator("tbody tr")).toHaveCount(2);
  await shot("neo4j script side by side");
  await page.getByTestId("qv-view-graph").click();
  await expect(page.getByTestId("qv-edges")).toHaveCount(0);
  await page.getByTestId("qv-view-table").click();
  await expect(page.getByTestId("qv-graph")).toHaveCount(0);
});

// req: scripts, neo4j, status
// req: scripts, neo4j, comments
test("a script writes and reports what changed", async ({ neo4jPage: page, shot }) => {
  await page.getByTestId("nav-scripts").click();
  const input = page.getByTestId("scripts-input");
  const status = page.getByTestId("scripts-status");

  await input.fill("CREATE (:QvScript {x: 1})-[:R]->(:QvScript)");
  await page.getByTestId("scripts-run-all").click();
  await expect(status).toContainText("2 nodes created, 1 relationship created");
  await shot("neo4j script status");

  // Split as Cypher: the `;` in the `//` comment does not end a statement.
  await input.fill("MATCH (n:QvScript) DETACH DELETE n; // read; them back\nMATCH (n:QvScript) RETURN count(n) AS c");
  await page.getByTestId("scripts-run-all").click();
  await expect(status).toContainText("2 statements · 1 row");
  await expect(page.getByTestId("scripts-output").locator("tbody tr")).toHaveText("0");
});

// req: connect, agent, add
test("the agent may add a Neo4j connection and run Cypher", async ({ neo4jPage: page, baseURL }) => {
  const sid = await sessionId(page);
  const name = `agent-neo-${uid(6)}`;
  const config = { host: NEO_HOST, port: Number(NEO_PORT), username: NEO_USER, password: NEO_PASSWORD };
  expect((await mcpCall(baseURL!, "add_connection", { name, type: "neo4j", config })).ok).toBeTruthy();

  const out = await mcpCall(baseURL!, "run_query", {
    session_id: sid,
    query: "MATCH (p:QvPerson) RETURN count(p) AS people",
    connection: name,
    database: "neo4j",
  });
  expect(out.ok, JSON.stringify(out)).toBeTruthy();
  expect(JSON.stringify(out)).toContain("3");
});

// --- The select view's graph (docs/user_guide/graph.md, "Graph results") ---

const TRIPLES = "MATCH (a:QvPerson)-[r]->(b) RETURN a, r, b";

/** A New query draft showing `cypher`. */
async function openGraph(page: Page, cypher: string): Promise<FrameLocator> {
  const frame = await openNewQuery(page);
  await executeSql(page, cypher);
  return frame;
}

/** The first row `cypher` returns. */
async function firstRow(page: Page, baseURL: string, cypher: string): Promise<string[]> {
  return (await mcpCall(baseURL, "run_query", { session_id: await sessionId(page), query: cypher })).rows[0];
}

/** From node `a` to node `b` of a graph of `drawn` nodes and relationships, whatever the zoom. */
async function span(graph: Locator, drawn: number, [a, b]: string[]): Promise<number[]> {
  const places = async () => JSON.parse((await graph.getAttribute("data-positions")) ?? "{}");
  await expect.poll(async () => Object.keys(await places()).length).toBe(drawn);
  const [at, zoom] = [await places(), Number(await graph.getAttribute("data-zoom"))];
  return [at[a].x - at[b].x, at[a].y - at[b].y].map((d) => Math.round(d / zoom));
}

/** Click the drawn node or relationship `cypher` returns the element id of. */
async function clickElement(page: Page, frame: Page | FrameLocator, baseURL: string, cypher: string): Promise<void> {
  const [id] = await firstRow(page, baseURL, cypher);
  const graph = frame.getByTestId("qv-graph");
  await expect(graph).toHaveAttribute("data-positions", /./);
  const at = JSON.parse((await graph.getAttribute("data-positions"))!)[id];
  expect(at, `${cypher} is not drawn`).toBeTruthy();
  await graph.click({ position: at });
}

// req: graph, view, opens
// req: graph, view, once
// req: graph, view, page
// req: graph, table, rows
// req: graph, table, side by side
// req: graph, table, as returned
test("a graph result opens as a graph, with the table and the rows behind the toggle", async ({ neo4jPage: page, shot }) => {
  const frame = await openGraph(page, TRIPLES);
  const graph = frame.getByTestId("qv-graph");
  // Five rows, but each node and relationship is drawn once.
  await expect(graph).toHaveAttribute("data-nodes", "5");
  await expect(graph).toHaveAttribute("data-edges", "5");
  await expect(graph.locator("canvas").first()).toBeVisible();
  await expect(frame.getByTestId("qv-view-graph")).toHaveAttribute("aria-pressed", "true");
  await expect(frame.getByTestId("qv-results")).toHaveCount(0);
  await shot("neo4j graph view");

  // Table: the same five nodes and five relationships, a row each.
  await frame.getByTestId("qv-view-table").click();
  const nodes = frame.getByTestId("qv-nodes");
  const edges = frame.getByTestId("qv-edges");
  await expect(nodes.locator("thead th")).toHaveText(["labels", "name", "age"]);
  await expect(nodes.locator("tbody tr")).toHaveCount(5);
  await expect(edges.locator("thead th")).toHaveText([/type/, /from/, /to/, /since|role/, /since|role/]);
  await expect(edges.locator("tbody tr")).toHaveCount(5);
  await expect(edges.locator("tbody tr").filter({ hasText: "2016" }).locator("td")).toContainText(["KNOWS", "Ada", "Ben"]);
  await expect(graph).toHaveCount(0);
  await shot("neo4j table view");

  // Side by side.
  await frame.getByTestId("qv-view-both").click();
  await expect(graph).toHaveAttribute("data-nodes", "5");
  await expect(nodes.locator("tbody tr")).toHaveCount(5);
  // The table on the left, the graph on the right.
  const [left, right] = [(await nodes.boundingBox())!, (await graph.boundingBox())!];
  expect(right.x).toBeGreaterThan(left.x + left.width - 1);
  await shot("neo4j graph and table side by side");

  // Rows: the result as returned.
  await frame.getByTestId("qv-view-rows").click();
  const output = frame.getByTestId("qv-results");
  await expect(output.locator("thead th")).toContainText(["a", "r", "b"]);
  await expect(output.locator("tbody tr")).toHaveCount(5);
  await expect(graph).toHaveCount(0);
  await expect(nodes).toHaveCount(0);

  await frame.getByTestId("qv-view-graph").click();
  await expect(graph).toHaveAttribute("data-nodes", "5");
  // Paging is the same in both views: the graph is the current page.
  await frame.getByTestId("qv-limit").fill("1");
  await frame.getByTestId("qv-limit").press("Enter");
  await expect(graph).toHaveAttribute("data-nodes", "2");
  await expect(graph).toHaveAttribute("data-edges", "1");
});

// req: graph, chips, listed
// req: graph, chips, table
// req: graph, chips, graph
// req: graph, travel, note
// req: graph, travel, click
test("a chip picks what the graph and the table show", async ({ neo4jPage: page, baseURL, shot }) => {
  const frame = await openGraph(page, TRIPLES);
  const chips = frame.getByTestId("qv-chips").getByRole("button");
  // MATCH order is not fixed: compare the chips sorted.
  await expect(chips).toHaveCount(5);
  expect((await chips.allTextContents()).sort()).toEqual(["All 10", "KNOWS 2", "QvCompany 2", "QvPerson 3", "WORKS_AT 3"]);
  await expect(frame.getByTestId("qv-chip-all")).toHaveAttribute("aria-pressed", "true");

  await frame.getByTestId("qv-chip-label-QvPerson").click();
  const graph = frame.getByTestId("qv-graph");
  await expect(graph).toHaveAttribute("data-nodes", "5"); // three people, and the two companies they work at
  await expect(frame.getByTestId("qv-travel-note")).toContainText("QvPerson 3 · neighbours 2 of 2");
  await shot("neo4j graph of one label and its neighbours");

  await frame.getByTestId("qv-view-table").click();
  const nodes = frame.getByTestId("qv-nodes");
  await expect(nodes.locator("thead th")).toHaveText(["labels", "name", "age"]);
  await expect(nodes.locator("tbody tr")).toHaveCount(3);
  await expect(nodes.locator("tbody tr").filter({ hasText: "Ada" })).toContainText("34");
  await expect(frame.getByTestId("qv-edges")).toHaveCount(0);
  await shot("neo4j table of one label");

  await frame.getByTestId("qv-chip-type-KNOWS").click();
  await expect(frame.getByTestId("qv-edges").locator("tbody tr")).toHaveCount(2);
  await expect(nodes).toHaveCount(0);

  // A click on a node travels to its first label.
  await frame.getByTestId("qv-view-graph").click();
  await clickElement(page, frame, baseURL!, "MATCH (p:QvPerson {name: 'Ada'}) RETURN elementId(p)");
  await expect(frame.getByTestId("qv-chip-label-QvPerson")).toHaveAttribute("aria-pressed", "true");
});

// req: graph, view, stay
test("a click keeps the drawn nodes in place, and another chip lays them out afresh", async ({ neo4jPage: page, baseURL }) => {
  const frame = await openGraph(page, "MATCH (a:QvPerson|QvCompany)-[r]->(b) RETURN a, r, b");
  const graph = frame.getByTestId("qv-graph");
  await frame.getByTestId("qv-chip-label-QvProduct").click();
  const makes = "MATCH (c:QvCompany)-[:MAKES]->(p:QvProduct) RETURN elementId(c), elementId(p)";
  const ends = await firstRow(page, baseURL!, makes);
  const placed = await span(graph, 3, ends);
  await clickElement(page, frame, baseURL!, makes);
  expect(await span(graph, 12, ends)).toEqual(placed);

  const works = await firstRow(page, baseURL!, "MATCH (p:QvPerson {name: 'Ada'})-[:WORKS_AT]->(c) RETURN elementId(p), elementId(c)");
  const apart = await span(graph, 12, works);
  await frame.getByTestId("qv-chip-label-QvPerson").click();
  expect(await span(graph, 10, works)).not.toEqual(apart);
});

// req: graph, chips, next page
test("a chip the next page lacks gives way to the opening chip", async ({ neo4jPage: page }) => {
  const frame = await openNewQuery(page);
  await frame.getByTestId("qv-limit").fill("3");
  await frame.getByTestId("qv-limit").press("Enter");
  // The three people, then the two companies.
  await executeSql(
    page,
    "MATCH (p:QvPerson) WITH collect(p) AS ps MATCH (c:QvCompany) WITH ps, collect(c) AS cs " +
      "UNWIND ps + cs AS n RETURN n",
  );
  await frame.getByTestId("qv-chip-label-QvPerson").click();
  await expect(frame.getByTestId("qv-chip-label-QvPerson")).toHaveAttribute("aria-pressed", "true");
  await frame.getByTestId("qv-next").click();
  await expect(frame.getByTestId("qv-chip-label-QvCompany")).toBeVisible();
  await expect(frame.getByTestId("qv-chip-all")).toHaveAttribute("aria-pressed", "true");
});

// req: graph, pick, details
// req: graph, pick, both
// req: graph, pick, clear
test("clicking a node or a relationship shows its details", async ({ neo4jPage: page, baseURL, shot }) => {
  const frame = await openGraph(page, TRIPLES);
  const details = frame.getByTestId("qv-details");
  await expect(details).toHaveCount(0);

  // Every node is already drawn, so a click redraws nothing: the canvas is the same one.
  await frame.getByTestId("qv-graph").locator("canvas").first().evaluate((c) => (c.dataset.kept = "yes"));
  await clickElement(page, frame, baseURL!, "MATCH (p:QvPerson {name: 'Ada'}) RETURN elementId(p)");
  await expect(details).toContainText("QvPerson");
  await expect(details).toContainText("Ada");
  await expect(frame.getByTestId("qv-graph").locator("canvas[data-kept]")).toHaveCount(1);
  await expect(details.locator("tr").filter({ hasText: "age" })).toContainText("34");
  await shot("neo4j node details");

  await clickElement(page, frame, baseURL!, "MATCH (:QvPerson {name: 'Ada'})-[r:KNOWS]->() RETURN elementId(r)");
  await expect(details).toContainText("KNOWS");
  await expect(details).toContainText("Ada → Ben");
  await expect(details.locator("tr").filter({ hasText: "since" })).toContainText("2016");
  await shot("neo4j relationship details");

  // What is picked in the graph is picked in the table, and the other way round.
  await frame.getByTestId("qv-view-table").click();
  const knows = frame.getByTestId("qv-edges").locator("tbody tr").filter({ hasText: "2016" });
  await expect(knows).toHaveAttribute("aria-current", "true");
  await expect(details).toContainText("Ada → Ben");
  const chloe = frame.getByTestId("qv-nodes").locator("tbody tr").filter({ hasText: "Chloe" });
  await chloe.click();
  await expect(chloe).toHaveAttribute("aria-current", "true");
  await expect(knows).not.toHaveAttribute("aria-current");
  await expect(details).toContainText("Chloe");
  await shot("neo4j table row picked");

  await frame.getByTestId("qv-view-both").click();
  const graph = frame.getByTestId("qv-graph");
  await expect(graph).toHaveAttribute("data-picked", /./);
  await expect(details).toContainText("Chloe");
  const ben = frame.getByTestId("qv-nodes").locator("tbody tr").filter({ hasText: "Ben" });
  await ben.focus();
  await ben.press("Enter");
  await expect(details).toContainText("Ben");
  await shot("neo4j picked side by side");

  // The background clears it, in the table too.
  await expect(graph).toHaveAttribute("data-positions", /./);
  await graph.click({ position: { x: 3, y: 3 } });
  await expect(details).toHaveCount(0);
  await expect(ben).not.toHaveAttribute("aria-current");
});

// req: graph, view, stand-in
// req: graph, table, alone
// req: graph, travel, stand-in
test("a relationship without its nodes still draws, and a scalar result stays a table", async ({ neo4jPage: page, baseURL }) => {
  const frame = await openGraph(page, "MATCH (:QvPerson)-[r:KNOWS]->() RETURN r");
  const graph = frame.getByTestId("qv-graph");
  await expect(graph).toHaveAttribute("data-edges", "2");
  await expect(graph).toHaveAttribute("data-nodes", "3"); // stand-ins for the ends the page lacks
  await expect(frame.getByTestId("qv-chips").getByRole("button")).toHaveText(["All 2", "KNOWS 2"]);
  // The table has the relationships, and no row for a node the page lacks.
  await frame.getByTestId("qv-view-table").click();
  await expect(frame.getByTestId("qv-edges").locator("tbody tr")).toHaveCount(2);
  await expect(frame.getByTestId("qv-nodes")).toHaveCount(0);
  await frame.getByTestId("qv-view-graph").click();
  // A click on a stand-in neither travels nor adds anything.
  await frame.getByTestId("qv-chip-type-KNOWS").click();
  await clickElement(page, frame, baseURL!, "MATCH (p:QvPerson {name: 'Ada'}) RETURN elementId(p)");
  await expect(graph).toHaveAttribute("data-picked", /./);
  await expect(frame.getByTestId("qv-chip-type-KNOWS")).toHaveAttribute("aria-pressed", "true");
  await expect(graph).toHaveAttribute("data-nodes", "3");

  await executeSql(page, "MATCH (p:QvPerson) RETURN p.name, count(*) AS c");
  await expect(frame.getByTestId("qv-results").locator("tbody tr")).toHaveCount(3);
  await expect(frame.getByTestId("qv-view-graph")).toHaveCount(0);
  await expect(frame.getByTestId("qv-chips")).toHaveCount(0);

  // A page past the last node holds no graph: the plain, empty table.
  await executeSql(page, "MATCH (p:QvPerson) RETURN p");
  await expect(graph).toHaveAttribute("data-nodes", "3");
  await frame.getByTestId("qv-next").click();
  await expect(frame.getByTestId("qv-view-graph")).toHaveCount(0);
  await expect(frame.getByTestId("qv-error")).toHaveCount(0);
  // Back on a page with nodes, the view is the graph again.
  await frame.getByTestId("qv-prev").click();
  await expect(graph).toHaveAttribute("data-nodes", "3");
});

// req: graph, chips, opening
// req: graph, travel, cap
// req: graph, travel, note
// req: graph, travel, click
// req: graph, travel, rows
// req: graph, travel, table pick
test("a large page draws 300 nodes, and a click travels", async ({ neo4jPage: page, shot }) => {
  const frame = await openNewQuery(page);
  await frame.getByTestId("qv-limit").fill("400");
  await frame.getByTestId("qv-limit").press("Enter");
  // Maps shaped like nodes and relationships: a ring of 400, and nothing written.
  await executeSql(
    page,
    "UNWIND range(1, 400) AS i RETURN {id: toString(i), labels: ['QvBig'], properties: {i: i}} AS n, " +
      "{id: 'r' + toString(i), type: 'NEXT', start: toString(i), end: toString(i % 400 + 1), properties: {}} AS r",
  );
  await expect(frame.getByTestId("qv-chip-label-QvBig")).toHaveAttribute("aria-pressed", "true");
  const graph = frame.getByTestId("qv-graph");
  await expect(graph).toHaveAttribute("data-nodes", "300");
  await expect(frame.getByTestId("qv-travel-note")).toContainText("QvBig 300 of 400");
  await frame.getByTestId("qv-view-both").click();
  await expect(frame.getByTestId("qv-nodes").locator("tbody tr")).toHaveCount(400);
  await shot("neo4j large page: 300 of 400 drawn");

  // Clicking the last node drawn brings in its neighbour past the cap.
  await expect(graph).toHaveAttribute("data-positions", /./);
  const at = JSON.parse((await graph.getAttribute("data-positions"))!)["300"];
  await graph.click({ position: at });
  await expect(graph).toHaveAttribute("data-picked", "300");
  await expect(graph).toHaveAttribute("data-nodes", "301");
  // Past 300 nodes, rows: many nodes share a height. Placed by relationships, hardly any two would.
  await expect(graph).toHaveAttribute("data-positions", /"301"/);
  const placed: Record<string, { x: number; y: number }> = JSON.parse((await graph.getAttribute("data-positions"))!);
  const heights = Array.from({ length: 301 }, (_, i) => Math.round(placed[String(i + 1)].y));
  expect(new Set(heights).size).toBeLessThan(60);
  await shot("neo4j large page: a click adds a neighbour, set out in rows");

  // A row past the 300 drawn is drawn too when picked in the table.
  await frame.getByTestId("qv-nodes").locator("tbody tr").nth(349).click();
  await expect(graph).toHaveAttribute("data-picked", "350");
  await expect(graph).toHaveAttribute("data-nodes", "302");
  await shot("neo4j large page: a picked row is drawn too");
});

// req: graph, view, move
// req: graph, view, pan
// req: graph, view, scroll
// req: graph, view, unfocused
// req: graph, view, page scroll
test("a drag moves a node or the whole graph, and scrolling zooms", async ({ neo4jPage: page, baseURL }) => {
  const frame = await openGraph(page, "MATCH (p:QvPerson) RETURN p"); // no relationships to click by mistake
  const graph = frame.getByTestId("qv-graph");
  const details = frame.getByTestId("qv-details");
  await expect(graph).toHaveAttribute("data-positions", /./);
  const query = "MATCH (p:QvPerson {name: 'Ada'}) RETURN elementId(p)";
  const out = await mcpCall(baseURL!, "run_query", { session_id: await sessionId(page), query });
  // Where Ada was drawn; `data-positions` does not follow a drag, so the test does.
  let { x, y } = JSON.parse((await graph.getAttribute("data-positions"))!)[out.rows[0][0]];
  const box = (await graph.boundingBox())!;
  const drag = async (fromX: number, fromY: number) => {
    await page.mouse.move(box.x + fromX, box.y + fromY);
    await page.mouse.down();
    await page.mouse.move(box.x + fromX + 40, box.y + fromY + 40, { steps: 5 });
    await page.mouse.up();
  };
  const clear = async () => {
    await graph.click({ position: { x: 3, y: box.height - 5 } });
    await expect(details).toHaveCount(0);
  };

  // Scrolling an unfocused graph is left to the page: no zoom, default not prevented.
  const scrollsPage = async () => {
    const zoom = await graph.getAttribute("data-zoom");
    await graph.hover({ position: { x: 3, y: 3 } });
    const prevented = graph.evaluate(
      () => new Promise((r) => window.addEventListener("wheel", (e) => setTimeout(() => r(e.defaultPrevented)), { capture: true, once: true })),
    );
    await graph.evaluate(() => {}); // the listener is on
    await page.mouse.wheel(0, -300);
    expect(await prevented).toBe(false);
    await expect(graph).toHaveAttribute("data-zoom", zoom!);
  };
  await scrollsPage(); // not clicked yet

  await drag(x, y); // the node
  await clear();
  await graph.click({ position: { x: x + 40, y: y + 40 } });
  await expect(details).toContainText("Ada");
  [x, y] = [x + 40, y + 40];
  await clear();

  await drag(3, 3); // the background
  await graph.click({ position: { x: x + 40, y: y + 40 } });
  await expect(details).toContainText("Ada");
  [x, y] = [x + 40, y + 40];
  await clear();

  // A node is 32px wide: 24px off its middle is the background, until it is zoomed.
  await graph.click({ position: { x, y: y - 24 } });
  await expect(details).toHaveCount(0);
  await expect(async () => {
    await graph.hover({ position: { x, y } }); // it zooms around the pointer
    await page.mouse.wheel(0, -300);
    await graph.click({ position: { x, y: y - 24 } });
    await expect(details).toContainText("Ada", { timeout: 500 });
  }).toPass();

  // While the page scrolls, a focused graph does not zoom.
  const zoomed = await graph.getAttribute("data-zoom");
  const scrolling = await graph.evaluate(() => window.setInterval(() => window.dispatchEvent(new Event("scroll")), 20));
  await page.waitForTimeout(100); // it has begun
  await page.mouse.wheel(0, 100);
  await expect(graph).toHaveAttribute("data-zoom", zoomed!);
  await graph.evaluate((_, id) => window.clearInterval(id), scrolling);

  // Clicking outside the widget's frame takes the focus away.
  await page.getByTestId("dashboard-view").click({ position: { x: 3, y: 3 } });
  await scrollsPage();
});

// req: graph, view, hidden
test("a graph in a hidden part of the page is drawn when shown", async ({ neo4jPage: page, baseURL }) => {
  const frame = await openDashboard(page, baseURL, {
    name: `hidden-${uid(6)}`,
    html:
      "<button id='show' onclick=\"document.getElementById('pane').style.display = ''\">Show</button>" +
      '<div id="pane" style="display: none"><qv-select-view query="g"></qv-select-view></div>',
    queries: { g: TRIPLES },
  });
  const graph = frame.getByTestId("qv-graph");
  await expect(graph).toHaveAttribute("data-nodes", "5");
  await expect(graph).toBeHidden();
  await frame.locator("#show").click();
  await expect(graph.locator("canvas").first()).toBeVisible();
  await clickElement(page, frame, baseURL!, "MATCH (p:QvPerson {name: 'Ada'}) RETURN elementId(p)");
  await expect(frame.getByTestId("qv-details")).toContainText("Ada");
});

// req: graph, view, snapshot
test("a snapshot keeps the graph as an image", async ({ neo4jPage: page, baseURL, browser }) => {
  const name = `graph-${uid(6)}`;
  const frame = await openDashboard(page, baseURL, {
    name,
    html: '<h1>People</h1><qv-select-view query="g"></qv-select-view>',
    queries: { g: TRIPLES },
  });
  await expect(frame.getByTestId("qv-graph")).toHaveAttribute("data-nodes", "5");
  await clickElement(page, frame, baseURL!, "MATCH (p:QvPerson {name: 'Ada'}) RETURN elementId(p)");
  await expect(frame.getByTestId("qv-details")).toContainText("Ada");

  const [download] = await Promise.all([page.waitForEvent("download"), page.getByTestId("dashboard-snapshot").click()]);
  const path = test.info().outputPath("graph.html");
  await download.saveAs(path);
  // The live graph is still a canvas.
  await expect(frame.getByTestId("qv-graph").locator("canvas").first()).toBeVisible();

  expect(readFileSync(path, "utf-8")).not.toContain("<script");
  const context = await browser.newContext({ javaScriptEnabled: false });
  const still = await context.newPage();
  await still.goto(`file://${path}`);
  const drawn = still.getByTestId("qv-graph");
  await expect(drawn.locator("img").first()).toBeVisible();
  await expect(drawn.locator("canvas")).toHaveCount(0);
  expect((await drawn.boundingBox())!.height).toBeGreaterThan(200);
  // The toggles, Fit and the chips are controls; the legend and what was picked stay.
  await expect(still.getByTestId("qv-view-graph")).toBeHidden();
  await expect(still.getByTestId("qv-chips")).toBeHidden();
  await expect(still.getByTestId("qv-graph-fit")).toBeHidden();
  await expect(still.getByTestId("qv-legend-toggle")).toBeHidden();
  await expect(still.getByTestId("qv-graph-legend")).toBeVisible();
  await expect(still.getByTestId("qv-details")).toContainText("Ada");
  await context.close();
});

// req: dashboard, params, not a placeholder
test("a Cypher map is not taken for a cast", async ({ neo4jPage: page, baseURL }) => {
  const frame = await openDashboard(page, baseURL, {
    name: `map-${uid(6)}`,
    html: '<qv-select-view query="q"></qv-select-view>',
    queries: { q: "WITH {name} AS name RETURN {name:name}.name AS n" },
    params: [{ name: "name", options: ["Ada"] }],
  });
  await expect(frame.getByTestId("qv-results").locator("tbody tr")).toHaveText(["Ada"]);
});
