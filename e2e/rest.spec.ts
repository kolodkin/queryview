// REST: an API's endpoints as tables, against the mock server `seeds.rest()`
// starts (the one the backend tests run on).
import type { Page } from "@playwright/test";

import {
  api,
  connectRest,
  executeSql,
  expect,
  openConnect,
  openNewQuery,
  sessionId,
  startNewConnection,
  tableRow,
  test,
} from "./fixtures";

const rowsOf = (page: Page) => page.getByTestId("explorer-output").locator("tbody tr");
const value = (page: Page, name: string) => page.locator(`[data-testid="rest-param-value"][data-param="${name}"]`);
const addParameter = async (page: Page, name: string): Promise<void> => {
  await page.getByTestId("rest-add").click();
  await page.getByTestId("rest-add-panel-filter").fill(name);
  await page.locator(`[data-testid="rest-add-item"][data-param="${name}"]`).click();
};

// req: connect, rest, schema
// req: connect, rest, form
// req: explorer, rest, endpoints
test("connects by the schema's URL and lists its endpoints", async ({ page, seeds, shot }) => {
  const url = await seeds.rest();
  await openConnect(page);
  await startNewConnection(page, "rest");
  await expect(page.getByTestId("rest-endpoints")).toBeVisible();
  await page.getByTestId("rest-schema_url").fill(`${url}/openapi.json`);
  await expect(page.getByTestId("rest-endpoints")).toHaveCount(0);
  await page.getByTestId("rest-test").click();
  await expect(page.getByTestId("rest-result")).toContainText("4 endpoints");
  await shot("rest form tested");

  await page.getByTestId("rest-connect").click();
  await expect(page.getByTestId("explorer-tables")).toContainText("Endpoints");
  await expect(page.getByTestId("explorer-table")).toHaveText(["/feed", "/secure", "/things", "/things/{id}"]);
});

// req: connect, rest, config
// req: explorer, rest, parameters, free
test("connects by typed endpoints, and takes any parameter", async ({ page, seeds }) => {
  const url = await seeds.rest();
  await openConnect(page);
  await startNewConnection(page, "rest");
  await page.getByTestId("rest-base_url").fill(`${url}/v1`);
  await page.getByTestId("rest-endpoints").fill("/things?limit=$limit&offset=$offset\n/things/{id}");
  await page.getByTestId("rest-connect").click();
  await tableRow(page, "/things").click();
  await expect(rowsOf(page).first()).toContainText("item-001");

  await page.getByTestId("rest-add").click();
  await page.getByTestId("rest-param-name").fill("search");
  await value(page, "search").fill("item-20");
  await page.getByTestId("rest-run").click();
  await expect(rowsOf(page)).toHaveCount(10);
  await expect(page.getByTestId("rest-request")).toHaveText("GET /things?search=item-20&limit=$limit&offset=$offset");
});

// req: explorer, rest, open
// req: explorer, rest, parameters
// req: explorer, rest, run
// req: explorer, rest, no where
test("narrows an endpoint by its parameters", async ({ page, seeds, shot }) => {
  await connectRest(page, await seeds.rest());
  await tableRow(page, "/things").click();
  await expect(rowsOf(page).first()).toContainText("item-001");
  await expect(page.getByTestId("orderby-menu")).toHaveCount(0);
  await expect(page.getByTestId("explorer-where")).toHaveCount(0);
  await page.getByTestId("explorer-next").click();
  await expect(rowsOf(page).first()).toContainText("item-051");

  await addParameter(page, "order");
  await value(page, "order").selectOption("desc");
  await addParameter(page, "tag");
  await expect(page.locator("datalist option")).toHaveCount(2);
  await value(page, "tag").fill("even, odd");
  await page.getByTestId("rest-run").click();
  await expect(rowsOf(page).first()).toContainText("item-250");
  await expect(page.getByTestId("explorer-offset")).toHaveText("offset 0");
  await expect(page.getByTestId("rest-request")).toContainText("order=desc&tag=even&tag=odd&limit=$limit");
  await shot("rest parameters");

  // One with a required parameter waits for it.
  await tableRow(page, "/things/{id}").click();
  await expect(page.getByTestId("rest-run")).toBeDisabled();
  await expect(page.getByTestId("explorer-output")).toHaveCount(0);
  await value(page, "id").fill("7");
  await page.keyboard.press("Enter");
  await expect(rowsOf(page)).toHaveCount(1);
  await expect(rowsOf(page)).toContainText("item-007");
});

// req: explorer, rest, paging
test("Next skips no row when the API caps its page", async ({ page, seeds }) => {
  await connectRest(page, await seeds.rest());
  await tableRow(page, "/things").click();
  await expect(rowsOf(page)).toHaveCount(50); // of the 100 asked for
  for (const first of ["item-051", "item-101"]) {
    await page.getByTestId("explorer-next").click();
    await expect(rowsOf(page).first()).toContainText(first);
  }
  for (const first of ["item-051", "item-001"]) {
    await page.getByTestId("explorer-prev").click();
    await expect(rowsOf(page).first()).toContainText(first);
  }
  await expect(page.getByTestId("explorer-prev")).toBeDisabled();
});

// req: explorer, rest, columns
test("a hidden column stays hidden and a new one shows", async ({ page, seeds }) => {
  await connectRest(page, await seeds.rest());
  // The second page's rows carry a field the first page's do not.
  await page.route("**/api/db/query", async (route) => {
    const res = await route.fetch();
    const body = await res.json();
    if (route.request().postDataJSON().offset > 0 && body.ok) {
      body.meta.push({ name: "extra", type: "String" });
      for (const row of body.data) row.push("new");
    }
    await route.fulfill({ response: res, json: body });
  });
  await tableRow(page, "/things").click();
  await page.getByTestId("fields-menu").click();
  await page.locator('[data-testid="field-toggle"][data-col="name"]').click();
  await page.keyboard.press("Escape");
  const head = page.getByTestId("explorer-output").locator("thead");
  await expect(head).not.toContainText("name");
  await page.getByTestId("explorer-next").click();
  await expect(head).toContainText("extra");
  await expect(head).not.toContainText("name");
});

// req: explorer, rest, switch
test("switching to a database sends it no REST request", async ({ page, seeds, baseURL }) => {
  const [url, seed] = [await seeds.rest(), await seeds.duckdb()];
  await connectRest(page, url);
  await tableRow(page, "/things").click();
  await expect(rowsOf(page).first()).toContainText("item-001");
  const sent: string[] = [];
  page.on("request", (r) => {
    if (r.url().endsWith("/api/db/query")) sent.push(r.postData() ?? "");
  });
  const headers = { "X-QV-Session": await sessionId(page) };
  const json = { type: "duckdb", path: seed, name: "after-rest", session: true };
  await api(`${baseURL}/api/db/connect`, { json, headers });
  await expect(tableRow(page, "items")).toBeVisible(); // on the next heartbeat
  expect(sent).toEqual([]);
});

// req: explorer, rest, cursor
test("an endpoint that pages by cursor shows its first page", async ({ page, seeds }) => {
  await connectRest(page, await seeds.rest());
  await tableRow(page, "/feed").click();
  await expect(rowsOf(page)).toHaveCount(40); // its stated maximum
  await expect(page.getByTestId("explorer-limit")).toHaveValue("40");
  await expect(page.getByTestId("rest-cursor-note")).toBeVisible();
  await expect(page.getByTestId("explorer-next")).toBeDisabled();
});

// req: explorer, rest, link
// req: explorer, rest, copy
// req: query, rest, rows
// req: query, rest, paging
// req: query, rest, request
// req: query, rest, error
test("a reload keeps the parameters, and the request runs on a dashboard", async ({ page, seeds, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await connectRest(page, await seeds.rest());
  await tableRow(page, "/things").click();
  await addParameter(page, "search");
  await value(page, "search").fill("item-1");
  await page.getByTestId("rest-run").click();
  await expect(rowsOf(page).first()).toContainText("item-100");
  await page.reload();
  await expect(value(page, "search")).toHaveValue("item-1");
  await expect(rowsOf(page).first()).toContainText("item-100");

  await page.getByTestId("rest-copy").click();
  await expect(page.getByTestId("rest-copy")).toHaveText("Copied");
  const request = await page.evaluate(() => navigator.clipboard.readText());
  expect(request).toBe("GET /things?search=item-1&limit=$limit&offset=$offset");

  const frame = await openNewQuery(page);
  await executeSql(page, request);
  const output = frame.getByTestId("qv-results");
  await frame.getByTestId("qv-limit").fill("2");
  await frame.getByTestId("qv-limit").press("Enter");
  await frame.getByTestId("qv-next").click();
  await expect(output.locator("tbody tr")).toContainText(["item-102", "item-103"]);
  await executeSql(page, "POST /things");
  await expect(frame.getByTestId("qv-error")).toContainText("only GET runs here");
  await executeSql(page, "GET /html");
  await expect(frame.getByTestId("qv-error")).toContainText("the answer is not JSON");
});

// req: scripts, rest
test("a script runs a request per statement", async ({ page, seeds }) => {
  await connectRest(page, await seeds.rest());
  await page.getByTestId("nav-scripts").click();
  await page.getByTestId("scripts-input").fill("# two requests\nGET /things/7;\nGET /things/8");
  await page.getByTestId("scripts-run-all").click();
  await expect(page.getByTestId("scripts-status")).toContainText("2 statements");
  await expect(page.getByTestId("scripts-output")).toContainText("item-008");
});
