// Dashboards run their queries through the path drivers.spec.ts covers per
// driver, so these run once on DuckDB (no service).
import { readFileSync } from "node:fs";

import { CH, DUCK, api, armRemote, closeQueries, chDb, connect, dashboardFrame, expect, holdRoute, openDashboard, savePostgresMarks, test, uid } from "./fixtures";

// Reads window.queries and writes a value into the DOM, so the test can
// assert the injected results reached the agent HTML. Styled as large,
// centered text for the screenshots; #out's text stays exactly the names.
const DASHBOARD_HTML =
  "<style>" +
  "html,body{height:100%;margin:0}" +
  "body{display:flex;align-items:center;justify-content:center;" +
  "font-family:system-ui,-apple-system,sans-serif}" +
  "#out{font-size:72px;font-weight:800;color:#4338ca;letter-spacing:-0.02em}" +
  "</style>" +
  "<div id='out'></div>" +
  "<script>" +
  "const items = window.queries && window.queries.items;" +
  "document.getElementById('out').textContent = items ? items.name.join(',') : 'NO DATA';" +
  "</script>";

// req: user_guide/dashboard/reopen-by-name
test("dashboard push and reopen", async ({ page, seeds, baseURL, shot }) => {
  await connect(page, DUCK, await seeds.duckdb());
  await shot("connected");

  const sessionId = await armRemote(page);
  await shot("remote control armed");

  // Push a dashboard the way the MCP tool would (via the REST mirror).
  const { body } = await api(`${baseURL}/api/dashboards`, {
    json: {
      session_id: sessionId,
      name: "sales",
      html: DASHBOARD_HTML,
      queries: { items: "SELECT name FROM items ORDER BY id" },
    },
  });
  expect(body.persisted).toBe(true);
  expect(body.pushed).toBe(true);

  // The browser navigated to the dashboard and the iframe rendered the values
  // injected as window.queries (column-oriented: items.name is the column).
  await expect(page).toHaveURL(/\/dashboard\?name=sales/);
  await expect(page.getByTestId("dashboard-view")).toBeVisible();
  const frame = page.frameLocator('[data-testid="dashboard-frame"]');
  await expect(frame.locator("#out")).toHaveText("alpha,beta,gamma");
  await shot("pushed dashboard rendered");

  // Reopen from the store (no live push): navigate directly to the deep link.
  await page.goto("/dashboard?name=sales", { waitUntil: "networkidle" });
  await expect(page.getByTestId("dashboard-view")).toBeVisible();
  await expect(frame.locator("#out")).toHaveText("alpha,beta,gamma");

  // The dropdown lists the saved dashboard.
  await expect(page.getByTestId("dashboard-select")).toContainText("sales");
  await shot("reopened from store");
});

// req: user_guide/dashboard_authoring/malformed-param
test("a malformed param is named above the dashboard, which still renders", async ({ page, seeds, baseURL, shot }) => {
  await connect(page, DUCK, await seeds.duckdb());
  const name = `odd ${uid(6)}`;
  await api(`${baseURL}/api/dashboards`, { json: { name, html: DASHBOARD_HTML, queries: { items: "SELECT name FROM items ORDER BY id" } } });
  // Saving refuses a malformed param, so one is put into the stored copy as it is read.
  await page.route(`**/api/dashboards/${encodeURIComponent(name)}?*`, async (route) => {
    const stored = await (await route.fetch()).json();
    await route.fulfill({ json: { ...stored, params: [{ name: "region", kind: "dropdown", options: ["eu"] }] } });
  });
  await page.goto(`/dashboard?name=${encodeURIComponent(name)}`);
  const warning = page.getByTestId("dashboard-warning");
  await expect(warning).toContainText("invalid params[0] 'region' kind must be one of");
  await expect(dashboardFrame(page).locator("#out")).toHaveText("alpha,beta,gamma");
  await shot("malformed param message");
  // It is not an error of the last action: a Snapshot that succeeds leaves it.
  await Promise.all([page.waitForEvent("download"), page.getByTestId("dashboard-snapshot").click()]);
  await expect(warning).toBeVisible();
  await expect(page.getByTestId("dashboard-error")).toHaveCount(0);
});

// req: architecture/dashboards/fail-fast
test("dashboard runqueries error shows banner", async ({ page, seeds, baseURL, shot }) => {
  // A dashboard whose query is invalid opens on a fail-fast error banner
  // instead of rendering the iframe.
  await connect(page, DUCK, await seeds.duckdb());
  await api(`${baseURL}/api/dashboards`, {
    json: { name: "broken", html: DASHBOARD_HTML, queries: { items: "SELECT name FROM no_such_table" } },
  });

  await page.goto("/dashboard?name=broken", { waitUntil: "networkidle" });
  await expect(page.getByTestId("dashboard-error")).toBeVisible();
  await expect(page.getByTestId("dashboard-error")).toContainText("items");
  await expect(page.getByTestId("dashboard-frame")).toHaveCount(0);
  await shot("fail-fast error banner");
});

// req: user_guide/dashboard_authoring/viewing-connection
test("a dashboard runs on the viewing sessions connection", async ({ page, seeds, baseURL }) => {
  // A saved dashboard names no connection: a disconnected session is told to
  // connect rather than failing on some connection the dashboard remembers.
  await connect(page, DUCK, await seeds.duckdb());
  await api(`${baseURL}/api/dashboards`, {
    json: { name: "portable", html: DASHBOARD_HTML, queries: { items: "SELECT name FROM items ORDER BY id" } },
  });

  await page.getByTestId("session-switcher").click();
  await page.getByTestId("session-new").click();
  // The switch lands on the new session's page (disconnected: Connect); wait
  // for it, or it would navigate away from a dashboard opened too early.
  await expect(page.getByTestId("connect-page")).toBeVisible();
  // Navigate inside the app: a reload would re-run the fixture's init script
  // and put the tab back on the original (connected) session.
  await page.getByTestId("nav-dashboard").click();
  await page.getByTestId("dashboard-select").selectOption("portable");

  await expect(page.getByTestId("dashboard-error")).toContainText("Connect to a database");
});

// Draws its own selector from window.params and re-runs via setParams; the
// results come back through onQueryResults without reloading the frame.
const PARAMS_HTML =
  "<button id='go' onclick=\"window.setParams({n: 'beta'})\">beta</button>" +
  "<div id='out'></div><div id='pick'></div>" +
  "<script>" +
  "function show(q){document.getElementById('out').textContent = q.items ? q.items.name.join(',') : 'NO DATA';}" +
  "show(window.queries);" +
  "document.getElementById('pick').textContent = window.params[0].options.join('|');" +
  "window.onQueryResults = function(q){show(q);};" +
  "</script>";

// req: user_guide/dashboard_authoring/set-params
test("dashboard params resolve and rerun through setParams", async ({ page, seeds, baseURL }) => {
  await connect(page, DUCK, await seeds.duckdb());
  await api(`${baseURL}/api/dashboards`, {
    json: {
      name: "picker",
      html: PARAMS_HTML,
      queries: { items: "SELECT name FROM items WHERE name = {n}" },
      params: [{ name: "n", options_query: "SELECT name FROM items ORDER BY id" }],
    },
  });

  await page.getByTestId("nav-dashboard").click();
  await page.getByTestId("dashboard-select").selectOption("picker");
  const frame = page.frameLocator('[data-testid="dashboard-frame"]');
  // options_query ran on the session; the first option is the default.
  await expect(frame.locator("#pick")).toHaveText("alpha|beta|gamma");
  await expect(frame.locator("#out")).toHaveText("alpha");

  await frame.locator("#go").click(); // the page calls setParams({n: 'beta'})
  await expect(frame.locator("#out")).toHaveText("beta");
});

// req: user_guide/dashboard_authoring/each-param
test("a query naming an each param is the rows of every value", async ({ page, seeds, baseURL }) => {
  await connect(page, DUCK, await seeds.duckdb());
  await openDashboard(page, baseURL, {
    name: "per value",
    html: PARAMS_HTML,
    queries: { items: "SELECT name FROM items WHERE name = {n}" },
    params: [{ name: "n", kind: "each", options_query: "SELECT name FROM items ORDER BY id" }],
  });
  await expect(dashboardFrame(page).locator("#out")).toHaveText("alpha,beta,gamma");
});

// req: user_guide/dashboard/rename-delete
test("rename and delete a saved dashboard", async ({ page, seeds, baseURL }) => {
  await connect(page, DUCK, await seeds.duckdb());
  const tag = uid(6);
  const [name, renamed] = [`ren ${tag}`, `ren ${tag} 2026`];
  await openDashboard(page, baseURL, { name, html: DASHBOARD_HTML, queries: { items: "SELECT name FROM items ORDER BY id" } });
  await expect(dashboardFrame(page).locator("#out")).toHaveText("alpha,beta,gamma");

  // An unsaved SQL-panel edit survives the rename.
  await page.getByTestId("dashboard-edit-queries").click();
  await page.getByTestId("dash-sql").fill("SELECT name FROM items WHERE id = 1");
  await closeQueries(page);
  page.once("dialog", (d) => d.accept(renamed));
  await page.getByTestId("dashboard-rename").click();
  const options = page.getByTestId("dashboard-select").locator("option");
  await expect.poll(() => new URL(page.url()).searchParams.get("name")).toBe(renamed);
  await expect.poll(() => options.allTextContents()).toContain(renamed);
  expect(await options.allTextContents()).not.toContain(name);
  await page.getByTestId("dashboard-edit-queries").click();
  await expect(page.getByTestId("dash-sql")).toHaveValue("SELECT name FROM items WHERE id = 1");
  expect((await api(`${baseURL}/api/dashboards/${encodeURIComponent(name)}`, { ok: false })).status).toBe(404);

  // Reloading opens the renamed dashboard from the store.
  await page.goto(`/dashboard?name=${encodeURIComponent(renamed)}`);
  await expect(dashboardFrame(page).locator("#out")).toHaveText("alpha,beta,gamma");

  page.once("dialog", (d) => d.accept());
  await page.getByTestId("dashboard-delete").click();
  await expect(page.getByTestId("dashboard-empty")).toBeVisible();
  expect(await options.allTextContents()).not.toContain(renamed);
  expect((await api(`${baseURL}/api/dashboards/${encodeURIComponent(renamed)}`, { ok: false })).status).toBe(404);
});

// req: user_guide/dashboard/snapshot
test("Snapshot downloads the dashboard as a static file", async ({ page, seeds, baseURL, browser }) => {
  await connect(page, DUCK, await seeds.duckdb());
  const frame = await openDashboard(page, baseURL, {
    name: "snap",
    html:
      '<qv-param name="pick"></qv-param><b id="v" data-qv-query="q" data-qv-column="name"></b>' +
      '<canvas id="c" width="40" height="20"></canvas>' +
      "<script>const x = document.getElementById('c').getContext('2d'); x.fillStyle = 'red'; x.fillRect(0, 0, 40, 20);</script>" +
      '<qv-select-view query="rows" limit="200" order-by="n desc" fields="n,p"></qv-select-view>',
    queries: { rows: "SELECT range AS n, range * 2 AS m, {pick} AS p FROM range(200)", q: "SELECT name FROM items WHERE name = {pick}" },
    params: [{ name: "pick", options_query: "SELECT name FROM items ORDER BY id" }],
  });
  await expect(frame.getByTestId("qv-results").locator("tbody tr")).toHaveCount(200);
  await expect(frame.getByTestId("qv-view-graph")).toHaveCount(0); // rows of SQL get no graph toggle
  await frame.getByTestId("qv-param").selectOption("beta");
  await expect(frame.locator("#v")).toHaveText("beta"); // the re-run landed
  // So did the widget's own: a snapshot taken while it is still querying is refused.
  await expect(frame.getByTestId("qv-results").locator("tbody tr").first()).toContainText("beta");

  const [download] = await Promise.all([page.waitForEvent("download"), page.getByTestId("dashboard-snapshot").click()]);
  expect(download.suggestedFilename()).toBe("snap.html");
  const path = test.info().outputPath("snap.html");
  await download.saveAs(path);

  // The live page is as it was: its canvas back in place, the widget still interactive.
  await expect(frame.locator("canvas#c")).toHaveCount(1);
  await expect(frame.getByTestId("qv-limit")).toBeVisible();
  await expect(frame.getByTestId("qv-caption")).toBeHidden();
  await expect(frame.getByTestId("qv-param")).toHaveValue("beta");

  // The file, in a browser that runs no JavaScript.
  const text = readFileSync(path, "utf-8");
  expect(text).not.toContain("<script");
  expect(text).not.toContain("window.queries");
  const context = await browser.newContext({ javaScriptEnabled: false });
  const still = await context.newPage();
  await still.goto(`file://${path}`);
  await expect(still.getByTestId("qv-results").locator("tbody tr")).toHaveCount(200);
  await expect(still.getByTestId("qv-limit")).toBeHidden();
  // In place of the controls, what they were set to.
  await expect(still.getByTestId("qv-caption")).toHaveText("200 rows · limit 200 · ordered by n desc");
  await expect(still.locator("img#c")).toBeVisible();
  await expect(still.locator("canvas")).toHaveCount(0);
  // A dropdown is its chosen value, not a list to pick from.
  await expect(still.getByTestId("qv-param")).toHaveText("beta");
  await expect(still.locator("select")).toHaveCount(0);
  // Every row laid out: no height cap, no scroll box.
  expect((await still.getByTestId("qv-results").boundingBox())!.height).toBeGreaterThan(3000);
  await context.close();
});

// req: user_guide/dashboard/snapshot
test("Snapshot wraps a long value between words, not inside them", async ({ page, seeds, baseURL, browser }) => {
  await connect(page, DUCK, await seeds.duckdb());
  // Half a dashboard's width, as in a two-column layout.
  const frame = await openDashboard(page, baseURL, {
    name: "wrap",
    html: '<div style="width: 640px"><qv-select-view query="rows"></qv-select-view></div>',
    queries: { rows: "SELECT 'Shakshuka' AS dish, 'Middle Eastern' AS cuisine, 1 AS n, repeat('x', 200) AS note" },
  });
  await expect(frame.getByTestId("qv-results").locator("tbody tr")).toHaveCount(1);
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByTestId("dashboard-snapshot").click()]);
  const path = test.info().outputPath("wrap.html");
  await download.saveAs(path);

  const context = await browser.newContext({ javaScriptEnabled: false });
  const still = await context.newPage();
  await still.goto(`file://${path}`);
  const cell = (text: string) => still.getByTestId("qv-results").locator(".cell-scroll", { hasText: text });
  const height = async (text: string) => (await cell(text).boundingBox())!.height;
  const line = await height("1");
  // One word stays on one line: the column is never narrower than it.
  expect(await height("Shakshuka")).toBe(line);
  expect(await height("Middle Eastern")).toBeLessThanOrEqual(2 * line);
  // A word wider than its cell is the one thing broken, and the table still fits.
  expect(await height("xxxx")).toBeGreaterThan(2 * line);
  expect((await still.getByTestId("qv-results").locator("table").boundingBox())!.width).toBeLessThanOrEqual(640);
  await context.close();
});

// req: user_guide/dashboard/snapshot
test("Snapshot is refused while a widget is loading", async ({ page, seeds, baseURL }) => {
  await connect(page, DUCK, await seeds.duckdb());
  const release = await holdRoute(page, "**/api/db/query");
  const frame = await openDashboard(page, baseURL, {
    name: "loading",
    html: '<qv-select-view query="rows"></qv-select-view>',
    queries: { rows: "SELECT name FROM items ORDER BY id" },
  });
  await expect(frame.getByTestId("qv-select-view")).toBeVisible();
  await page.getByTestId("dashboard-snapshot").click();
  await expect(page.getByTestId("dashboard-error")).toContainText("The dashboard is still loading");

  release();
  await expect(frame.getByTestId("qv-results").locator("tbody tr")).toHaveCount(3);
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByTestId("dashboard-snapshot").click()]);
  expect(download.suggestedFilename()).toBe("loading.html");
  await expect(page.getByTestId("dashboard-error")).toHaveCount(0); // the refusal is cleared
});

// req: user_guide/dashboard/snapshot
test("Snapshot is not held up by a qv- tag the bundle does not know", async ({ page, seeds, baseURL }) => {
  await connect(page, DUCK, await seeds.duckdb());
  const frame = await openDashboard(page, baseURL, {
    name: "unknown-tag",
    html: '<qv-nope></qv-nope><b id="v" data-qv-query="q"></b>',
    queries: { q: "SELECT name FROM items ORDER BY id" },
  });
  await expect(frame.locator("#v")).toHaveText("alpha");
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByTestId("dashboard-snapshot").click()]);
  expect(download.suggestedFilename()).toBe("unknown-tag.html");
});

// req: user_guide/dashboard/picker
test("the dashboard's name can be copied", async ({ page, context, seeds, baseURL }) => {
  await connect(page, DUCK, await seeds.duckdb());
  await expect(page.getByTestId("dashboard-copy")).toHaveCount(0); // nothing open: nothing to copy
  await openDashboard(page, baseURL, { name: "copy me", html: "<p>hi</p>", queries: {} });
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.getByTestId("dashboard-copy").click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe("copy me");
});

// req: user_guide/dashboard/sql-panel-connection
test("the SQL panel makes a dashboard federated and back", async ({ page, seeds, baseURL }) => {
  await connect(page, CH, await seeds.testDb());
  const pg = await savePostgresMarks(baseURL, seeds);
  try {
    const frame = await openDashboard(page, baseURL, {
      name: `panel-${uid()}`,
      html: '<b id="m" data-qv-query="m" data-qv-column="v"></b>',
      queries: { m: "SELECT v FROM marks" },
    });
    await expect(frame.locator("#m")).toHaveText("from-clickhouse");

    await page.getByTestId("dashboard-edit-queries").click();
    await page.getByTestId("dash-sql-federated").check();
    await page.getByTestId("dash-sql-connection").selectOption(pg.name);
    await page.getByTestId("dash-sql-execute").click();
    await closeQueries(page);
    await expect(frame.locator("#m")).toHaveText("from-postgres");
    await expect(page.getByTestId("federated-pill")).toContainText("Federated");

    await page.getByTestId("dashboard-edit-queries").click();
    await page.getByTestId("dash-sql-federated").uncheck();
    await page.getByTestId("dash-sql-execute").click();
    await closeQueries(page);
    await expect(frame.locator("#m")).toHaveText("from-clickhouse");
    await expect(page.getByTestId("federated-pill")).toHaveCount(0);
    await expect(page.getByTestId("connection-status")).toContainText(`clickhouse · ${chDb()}`);
  } finally {
    await pg.drop();
  }
});

// req: user_guide/dashboard_authoring/skip-when, user_guide/dashboard_authoring/on-error-report, user_guide/dashboard_authoring/query-status
test("a param picks the tenants that run, and one that fails leaves the others", async ({ page, seeds, baseURL }) => {
  await connect(page, DUCK, await seeds.duckdb());
  const tenants = (text: string) => ({ param: "tenants", has_line: text });
  const frame = await openDashboard(page, baseURL, {
    name: `tenants ${uid()}`,
    html: `<pre id="s"></pre>
<button id="both" onclick="setParams({tenants: 'duck\\ngone'})">both</button>
<button id="none" onclick="setParams({tenants: ''})">none</button>
<script>
  window.onQueryResults = function () {
    var st = Object.entries(window.queryStatus).map(function (e) { return e[0] + '=' + e[1].status; }).sort();
    document.getElementById('s').textContent = st.join(' ') + ' | ' + Object.keys(window.queries).join(',');
  };
  window.onQueryResults();
</script>`,
    queries: {
      duck: { connection: DUCK.id, query: "SELECT name FROM items", when: tenants("duck") },
      gone: { connection: `missing-${uid()}`, query: "SELECT 1", on_error: "report", when: tenants("gone") },
    },
    params: [{ name: "tenants", kind: "text", default: "duck" }],
  });
  await expect(frame.locator("#s")).toHaveText("duck=ok gone=skipped | duck");
  await frame.locator("#both").click();
  await expect(frame.locator("#s")).toHaveText("duck=ok gone=failed | duck");
  await frame.locator("#none").click();
  await expect(frame.locator("#s")).toHaveText("duck=skipped gone=skipped | ");
});

// req: user_guide/dashboard_authoring/query-status, user_guide/dashboard_authoring/skip-when
test("a failed re-run drops the skipped tenant's rows, and a widget honors when", async ({ page, seeds, baseURL }) => {
  await connect(page, DUCK, await seeds.duckdb());
  const tenants = (text: string) => ({ param: "tenants", has_line: text });
  const frame = await openDashboard(page, baseURL, {
    name: `switch ${uid()}`,
    html: `<b id="v" data-qv-query="duck" data-qv-column="name"></b><pre id="s"></pre>
<button id="gone" onclick="setParams({tenants: 'gone'})">gone</button>
<qv-select-view query="rows"></qv-select-view>
<script>window.onQueryResults = function (q, p, m) {
  document.getElementById('s').textContent = (m ? 'failed' : 'ok') + ' | ' + Object.keys(q).join(',');
};</script>`,
    queries: {
      duck: { connection: DUCK.id, query: "SELECT name FROM items ORDER BY name", when: tenants("duck") },
      gone: { connection: `missing-${uid()}`, query: "SELECT 1", on_error: "report", when: tenants("gone") },
      rows: { connection: DUCK.id, query: "SELECT name FROM items", when: tenants("duck") },
    },
    params: [{ name: "tenants", kind: "text", default: "duck" }],
  });
  await expect(frame.locator("#v")).toHaveText("alpha");
  await expect(frame.getByTestId("qv-results")).toContainText("alpha");
  await frame.locator("#gone").click();
  await expect(frame.locator("#s")).toHaveText("failed | ");
  await expect(frame.locator("#v")).toHaveText("—");
  await expect(frame.locator("qv-select-view")).toContainText("Skipped");
});

// req: user_guide/dashboard/execute, user_guide/dashboard_authoring/on-error-report
test("an edited query that reports its error leaves the other tenants on Execute", async ({ page, seeds, baseURL }) => {
  await connect(page, DUCK, await seeds.duckdb());
  const tenant = { connection: DUCK.id, query: "SELECT name FROM items ORDER BY name", on_error: "report" };
  const frame = await openDashboard(page, baseURL, {
    name: `edit ${uid()}`,
    html: `<b id="v" data-qv-query="one" data-qv-column="name"></b><pre id="s"></pre>
<script>window.onQueryResults = function () {
  document.getElementById('s').textContent = Object.keys(queryStatus).map(function (n) { return n + '=' + queryStatus[n].status; }).sort().join(' ')
    + ' | ' + connections.map(function (c) { return c.status; }).join();
};</script>`,
    queries: { one: tenant, two: tenant },
  });
  await expect(frame.locator("#v")).toHaveText("alpha");
  await page.getByTestId("dashboard-edit-queries").click();
  await page.getByTestId("dash-sql-query").selectOption("two");
  await page.getByTestId("dash-sql").fill("SELECT nope FROM items");
  await page.getByTestId("dash-sql-execute").click();
  await expect(frame.locator("#s")).toHaveText("one=ok two=failed | failed");
  await expect(frame.locator("#v")).toHaveText("alpha");
  await expect(page.getByTestId("dashboard-error")).toHaveCount(0);
});

// req: user_guide/queryview/federated-pill
test("a locked and an unknown connection show in the pill, and Unlock opens the locked one", async ({ page, seeds, baseURL }) => {
  const pg = await savePostgresMarks(baseURL, seeds);
  const passphrase = "open sesame";
  try {
    // Locked from another session: this tab holds no token.
    await api(`${baseURL}/api/db/lock`, { json: { name: pg.name, passphrase }, headers: pg.headers });
    const missing = `missing-${uid()}`;
    const name = `locked-${uid()}`;
    await api(`${baseURL}/api/dashboards`, {
      json: {
        name,
        html: '<b id="pg" data-qv-query="pg" data-qv-column="v"></b>',
        queries: {
          pg: { connection: pg.name, query: "SELECT v FROM marks" },
          gone: { connection: missing, query: "SELECT 1" },
        },
      },
    });
    await page.goto("/");
    await page.getByTestId("nav-dashboard").click();
    await page.getByTestId("dashboard-select").selectOption(name);
    await page.getByTestId("federated-pill").click();
    const rows = page.getByTestId("federated-pill-row");
    await expect(rows.filter({ hasText: pg.name })).toContainText("🔒");
    await expect(rows.filter({ hasText: missing })).toContainText("⚪");
    await expect(rows.filter({ hasText: missing })).toContainText("Not a connection here");

    // A prompt left open does not come back with the next federated dashboard.
    await rows.filter({ hasText: pg.name }).getByTestId("federated-unlock").click();
    await expect(page.getByTestId("passphrase-input")).toBeVisible();
    await page.getByTestId("dashboard-select").selectOption("");
    await expect(page.getByTestId("federated-pill")).toHaveCount(0);
    await page.getByTestId("dashboard-select").selectOption(name);
    await expect(page.getByTestId("federated-pill")).toBeVisible();
    await expect(page.getByTestId("passphrase-input")).toHaveCount(0);

    await page.getByTestId("federated-pill").click();
    await rows.filter({ hasText: pg.name }).getByTestId("federated-unlock").click();
    await page.getByTestId("passphrase-input").fill(passphrase);
    await page.getByTestId("passphrase-submit").click();
    await expect(rows.filter({ hasText: pg.name })).toContainText("🟢");
    // Runs fail fast: the unknown connection's query still fails the dashboard.
    await expect(page.getByTestId("dashboard-error")).toContainText(`gone: unknown connection "${missing}"`);
  } finally {
    await api(`${baseURL}/api/db/lock`, { method: "DELETE", json: { name: pg.name, passphrase }, ok: false });
    await pg.drop();
  }
});

// req: user_guide/queryview/federated-pill
test("closing a federated dashboard shows the session's pill again", async ({ page, seeds, baseURL }) => {
  await connect(page, CH, await seeds.testDb());
  const name = `fed-close-${uid()}`;
  await api(`${baseURL}/api/dashboards`, {
    json: { name, html: "<p></p>", queries: { a: { connection: "clickhouse", query: "SELECT 1" } } },
  });
  await page.getByTestId("nav-dashboard").click();
  await page.getByTestId("dashboard-select").selectOption(name);
  await expect(page.getByTestId("federated-pill")).toContainText("Federated · 1 connection");
  await expect(page.getByTestId("connection-status")).toHaveCount(0);

  await page.getByTestId("dashboard-select").selectOption("");
  await expect(page.getByTestId("federated-pill")).toHaveCount(0);
  await expect(page.getByTestId("connection-status")).toContainText(`clickhouse · ${chDb()}`);
});

// req: user_guide/queryview/federated-pill
test("a re-run answering after the page was left leaves no federated pill", async ({ page, seeds, baseURL }) => {
  await connect(page, CH, await seeds.testDb());
  const name = `fed-late-${uid()}`;
  await api(`${baseURL}/api/dashboards`, {
    json: {
      name,
      html: '<qv-param name="pick"></qv-param><b id="v" data-qv-query="q" data-qv-column="v"></b>',
      queries: { q: { connection: "clickhouse", query: "SELECT {pick} AS v" } },
      params: [{ name: "pick", options: ["a", "b"] }],
    },
  });
  await page.getByTestId("nav-dashboard").click();
  await page.getByTestId("dashboard-select").selectOption(name);
  const frame = dashboardFrame(page);
  await expect(frame.locator("#v")).toHaveText("a");
  await expect(page.getByTestId("federated-pill")).toBeVisible();

  const release = await holdRoute(page, "**/api/runqueries");
  await frame.getByTestId("qv-param").selectOption("b");
  await page.getByTestId("nav-explorer").click();
  await expect(page.getByTestId("federated-pill")).toHaveCount(0);
  const answered = page.waitForResponse("**/api/runqueries");
  release();
  await answered;
  await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
  await expect(page.getByTestId("federated-pill")).toHaveCount(0);
  await expect(page.getByTestId("connection-status")).toContainText(`clickhouse · ${chDb()}`);
});

// req: user_guide/dashboard_authoring/federated
test("a dashboard mixing SQL strings and connection entries is refused", async ({ baseURL }) => {
  const r = await api(`${baseURL}/api/dashboards`, {
    json: {
      name: `mixed-${uid()}`,
      html: "<p></p>",
      queries: { a: "SELECT 1", b: { connection: "warehouse", query: "SELECT 1" } },
    },
    ok: false,
  });
  expect(r.status).toBe(400);
  expect(JSON.stringify(r.body)).toContain("every query and options_query names a connection, or none does");
});
