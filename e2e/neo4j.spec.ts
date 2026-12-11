// Neo4j: Cypher through the same pages SQL uses. One file, run serially:
// Neo4j Community has a single user database, so every test here shares the
// `Qv*` graph `seeds.graph()` creates.
import {
  NEO_HOST,
  NEO_PASSWORD,
  NEO_PORT,
  NEO_USER,
  connectNeo4j,
  executeSql,
  expect,
  mcpCall,
  openConnect,
  openNewQuery,
  sessionId,
  startNewConnection,
  tableRow,
  test,
  uid,
} from "./fixtures";

test.describe.configure({ mode: "serial" });

// req: user_guide/connect/add-connection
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

// req: user_guide/query/cypher
test("runs Cypher as written and pages it", async ({ page, seeds, shot }) => {
  await seeds.graph();
  await connectNeo4j(page);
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

// req: user_guide/query/cypher
test("a query cannot write", async ({ page, seeds }) => {
  await seeds.graph();
  await connectNeo4j(page);
  const frame = await openNewQuery(page);
  await executeSql(page, "CREATE (:QvTmp)");
  await expect(frame.getByTestId("qv-error")).toContainText("read access mode");
});

// req: user_guide/explorer/neo4j-labels
test("the Explorer lists labels with node counts", async ({ page, seeds, shot }) => {
  await seeds.graph();
  await connectNeo4j(page);
  await page.getByTestId("nav-explorer").click();
  for (const [label, count] of [["QvPerson", 3], ["QvCompany", 2], ["QvProduct", 1]] as const) {
    await expect(tableRow(page, label).getByTestId("explorer-table-meta")).toHaveText(`${count} rows`);
  }
  await tableRow(page, "QvPerson").click();
  const output = page.getByTestId("explorer-output");
  await expect(output.locator("tbody tr")).toHaveCount(3);
  await expect(output).toContainText("Ada");
  await shot("neo4j explorer label");
});

// req: user_guide/scripts/neo4j-script
test("a script writes and reports what changed", async ({ page, seeds, shot }) => {
  await seeds.graph();
  await connectNeo4j(page);
  await page.getByTestId("nav-scripts").click();
  const input = page.getByTestId("scripts-input");
  const status = page.getByTestId("scripts-status");

  await input.fill("CREATE (:QvTmp {x: 1})-[:R]->(:QvTmp)");
  await page.getByTestId("scripts-run-all").click();
  await expect(status).toContainText("2 nodes created, 1 relationship created");
  await shot("neo4j script status");

  // Split as Cypher: the `;` in the `//` comment does not end a statement.
  await input.fill("MATCH (n:QvTmp) DETACH DELETE n; // read; them back\nMATCH (n:QvTmp) RETURN count(n) AS c");
  await page.getByTestId("scripts-run-all").click();
  await expect(status).toContainText("2 statements · 1 row");
  await expect(page.getByTestId("scripts-output").locator("tbody tr")).toHaveText("0");
});

// req: architecture/mcp/connections
test("the agent may add a Neo4j connection and run Cypher", async ({ page, seeds, baseURL }) => {
  await seeds.graph();
  await connectNeo4j(page);
  const sid = await sessionId(page);
  const name = `agent-neo-${uid(6)}`;
  const config = { host: NEO_HOST, port: Number(NEO_PORT), username: NEO_USER, password: NEO_PASSWORD };
  expect((await mcpCall(baseURL!, "add_connection", { session_id: sid, name, type: "neo4j", config })).ok).toBeTruthy();
  expect((await mcpCall(baseURL!, "use_connection", { session_id: sid, name, database: "neo4j" })).ok).toBeTruthy();
  await expect(page.getByTestId("connection-status")).toContainText(`${name} · neo4j`);

  const out = await mcpCall(baseURL!, "run_sql", {
    session_id: sid,
    sql: "MATCH (p:QvPerson) RETURN count(p) AS people",
  });
  expect(out.ok, JSON.stringify(out)).toBeTruthy();
  expect(JSON.stringify(out)).toContain("3");
});
