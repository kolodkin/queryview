// GraphQL: an API through the same pages SQL uses, against the mock server
// `seeds.graphql()` starts (the one the backend tests run on).
import {
  connectGraphql,
  executeSql,
  expect,
  openConnect,
  openNewQuery,
  startNewConnection,
  tableRow,
  test,
} from "./fixtures";

// req: connect, graphql, no picker
// req: connect, add, form
test("connects to a GraphQL API by URL, with no database to pick", async ({ page, seeds, shot }) => {
  const url = await seeds.graphql();
  await openConnect(page);
  await startNewConnection(page, "graphql");
  await page.getByTestId("gql-url").fill(`${url}/graphql`);
  await page.getByTestId("gql-test").click();
  await expect(page.getByTestId("gql-result")).toContainText("__typename returned Query");
  await shot("graphql form tested");

  await page.getByTestId("gql-connect").click();
  await expect(page.getByTestId("graphql-form")).toHaveCount(0);
  await expect(page.getByTestId("connection-status")).toContainText("graphql");
  await expect(page.getByTestId("db-picker")).toHaveCount(0);
});

// req: connect, graphql, header
// req: connect, graphql, oauth
test("signs in with a header, or with OAuth client credentials", async ({ page, seeds }) => {
  const url = await seeds.graphql();
  await openConnect(page);
  await startNewConnection(page, "graphql");
  const result = page.getByTestId("gql-result");
  await page.getByTestId("gql-url").fill(`${url}/secure`);
  await page.getByTestId("gql-test").click();
  await expect(result).toContainText("HTTP 401");

  await page.getByTestId("gql-header").fill("X-Api-Key");
  await page.getByTestId("gql-password").fill("k1");
  await page.getByTestId("gql-test").click();
  await expect(result).toContainText("__typename returned Query");

  await page.getByTestId("gql-password").fill("wrong");
  await page.getByTestId("gql-token_url").fill(`${url}/token`);
  await page.getByTestId("gql-client_id").fill("qv");
  await page.getByTestId("gql-test").click();
  await expect(result).toContainText("token request failed: HTTP 401");
  await page.getByTestId("gql-password").fill("s3cret");
  await page.getByTestId("gql-test").click();
  await expect(result).toContainText("__typename returned Query");
});

// req: explorer, graphql, fields
// req: explorer, graphql, rows
// req: explorer, graphql, no where
test("the Explorer lists root query fields and browses one", async ({ page, seeds, shot }) => {
  await connectGraphql(page, await seeds.graphql());
  await page.getByTestId("nav-explorer").click();
  await expect(tableRow(page, "itemsConnection")).toBeVisible();
  await expect(tableRow(page, "item")).toHaveCount(0); // needs an argument
  await tableRow(page, "items").click();
  const rows = page.getByTestId("explorer-output").locator("tbody tr");
  await expect(rows).toHaveCount(3);
  await expect(rows.first()).toContainText("item-001");
  await expect(page.getByTestId("field-pickers")).toBeVisible();
  await expect(page.getByTestId("explorer-where")).toHaveCount(0);
  // A field that only wraps a list shows the list's rows.
  await tableRow(page, "itemPage").click();
  await expect(rows).toHaveCount(100);
  await shot("graphql explorer");
});

// req: explorer, cursor, next
// req: explorer, cursor, previous
// req: explorer, cursor, label
// req: explorer, cursor, restart
test("a cursor-paged field offers Next and shows the cursor, not an offset", async ({ page, seeds, shot }) => {
  await connectGraphql(page, await seeds.graphql());
  await page.getByTestId("nav-explorer").click();
  await tableRow(page, "itemsConnection").click();
  const rows = page.getByTestId("explorer-output").locator("tbody tr");
  const [label, prev, next] = ["explorer-offset", "explorer-prev", "explorer-next"].map((id) => page.getByTestId(id));
  await expect(rows.first()).toContainText("item-001");
  await expect(label).toHaveText("cursor");
  await expect(prev).toBeDisabled();

  await next.click();
  await expect(rows.first()).toContainText("item-101");
  await expect(label).toHaveText(/^cursor ….{5}$/);
  await expect(label).toHaveAttribute("title", "Y3Vyc29yOjk5"); // the whole cursor: base64 of cursor:99
  await expect(prev).toBeDisabled();
  await shot("graphql cursor page");

  // The last page has no next; Refresh starts again from the first.
  await next.click();
  await expect(rows.first()).toContainText("item-201");
  await expect(next).toBeDisabled();
  await page.getByTestId("explorer-refresh").click();
  await expect(rows.first()).toContainText("item-001");
  await expect(label).toHaveText("cursor");
});

// req: explorer, cursor, restart
test("a new limit and a new order start a cursor-paged field again", async ({ page, seeds }) => {
  await connectGraphql(page, await seeds.graphql());
  await page.getByTestId("nav-explorer").click();
  await tableRow(page, "itemsConnection").click();
  const first = page.getByTestId("explorer-output").locator("tbody tr").first();
  const [label, next] = ["explorer-offset", "explorer-next"].map((id) => page.getByTestId(id));
  await next.click();
  await expect(first).toContainText("item-101");
  await page.getByTestId("explorer-limit").fill("20");
  await page.keyboard.press("Tab");
  await expect(first).toContainText("item-001");
  await expect(label).toHaveText("cursor");

  await next.click();
  await expect(first).toContainText("item-021");
  await page.getByTestId("orderby-menu").click();
  await page.locator('[data-testid="orderby-add"][data-col="id"]').click();
  await expect(first).toContainText("item-001");
  await expect(label).toHaveText("cursor");
});

// req: explorer, graphql, refused
test("an API without introspection says so, and its queries still run", async ({ page, seeds }) => {
  await connectGraphql(page, await seeds.graphql(), "/noschema");
  await expect(page.getByTestId("explorer-tables")).toContainText("the API refused introspection");
  const frame = await openNewQuery(page);
  await executeSql(page, "{ shop { name } }");
  await expect(frame.getByTestId("qv-results").locator("tbody tr")).toHaveCount(1);
});

// req: explorer, cursor, offset
test("an offset-paged field keeps the usual pager", async ({ page, seeds }) => {
  await connectGraphql(page, await seeds.graphql());
  await page.getByTestId("nav-explorer").click();
  await tableRow(page, "itemsPaged").click();
  const rows = page.getByTestId("explorer-output").locator("tbody tr");
  await expect(rows.first()).toContainText("item-001");
  await page.getByTestId("explorer-next").click();
  await expect(rows.first()).toContainText("item-101");
  await expect(page.getByTestId("explorer-offset")).toHaveText("offset 100");
  await expect(page.getByTestId("explorer-prev")).toBeEnabled();
});

// req: query, graphql, rows
// req: query, graphql, paging
// req: query, graphql, read only
test("a GraphQL query runs as written, pages by its variables, and cannot mutate", async ({ page, seeds }) => {
  await connectGraphql(page, await seeds.graphql());
  const frame = await openNewQuery(page);
  await executeSql(
    page,
    "query ($limit: Int, $offset: Int) { itemsPaged(limit: $limit, offset: $offset) { id name } }",
  );
  const output = frame.getByTestId("qv-results");
  await expect(output.locator("thead th")).toContainText(["id", "name"]);
  await frame.getByTestId("qv-limit").fill("2");
  await frame.getByTestId("qv-limit").press("Enter");
  await expect(output.locator("tbody tr")).toHaveCount(2);
  await frame.getByTestId("qv-next").click();
  await expect(output.locator("tbody tr")).toContainText(["item-003", "item-004"]);

  await executeSql(page, 'mutation { addItem(name: "x") { id } }');
  await expect(frame.getByTestId("qv-error")).toContainText("only a query runs here");
});

// req: scripts, graphql, document
// req: scripts, graphql, mutation
test("a script runs a document per ;, and may mutate", async ({ page, seeds, shot }) => {
  await connectGraphql(page, await seeds.graphql());
  await page.getByTestId("nav-scripts").click();
  // The `;` inside the string does not split; the one after the query does.
  await page
    .getByTestId("scripts-input")
    .fill('{ shop { name } };\nmutation { addItem(name: "made; by script") { name } }');
  await page.getByTestId("scripts-run-all").click();
  await expect(page.getByTestId("scripts-status")).toContainText("2 statements");
  await expect(page.getByTestId("scripts-output")).toContainText("made; by script");
  await shot("graphql script");
});
