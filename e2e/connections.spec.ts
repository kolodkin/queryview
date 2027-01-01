// Saved cards edit and delete, and passphrase-locked connections: the tab that
// knows the passphrase keeps working, the agent is refused on every path, and a
// lock survives a reload but asks again in a fresh tab
// (docs/user_guide/connect.md#locked-connections).
import { copyFileSync, existsSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import type { Browser, Page } from "@playwright/test";
import {
  AGENT_DIR,
  CH,
  CH_HOST,
  CH_PASSWORD,
  CH_PORT,
  CH_USER,
  DUCK,
  api,
  armRemote,
  caseById,
  chDb,
  chExec,
  connCard as card,
  connect,
  dashboardFrame,
  expect,
  mcpCall,
  openConnect,
  openNewQuery,
  startNewConnection,
  sessionId,
  startApp,
  executeSql,
  test,
  uid,
} from "./fixtures";

const PASSPHRASE = "open sesame";

async function answerPrompt(page: Page, passphrase: string): Promise<void> {
  await expect(page.getByTestId("passphrase-prompt")).toBeVisible();
  await page.getByTestId("passphrase-input").fill(passphrase);
  await page.getByTestId("passphrase-submit").click();
}

// req: connect, session only, save
test("Save keeps a session connection as a saved one", async ({ page, seeds, baseURL }) => {
  const seed = await seeds.duckdb();
  await connect(page, DUCK, seed);
  const name = `side_${uid(6)}`;
  const added = await api(`${baseURL}/api/db/connect`, {
    json: { type: "duckdb", path: seed, name, session: true },
    headers: { "X-QV-Session": await sessionId(page) },
  });
  expect(added.body.ok).toBe(true);
  const headers = { "X-QV-Session": await sessionId(page) };
  try {
    await openConnect(page);
    await expect(card(page, DUCK.id).getByTestId("conn-save")).toHaveCount(0); // already saved
    await expect(card(page, name).getByTestId("conn-edit")).toHaveCount(0);
    await card(page, name).getByTestId("conn-save").click();
    await expect(card(page, name).getByTestId("conn-save")).toHaveCount(0);
    await expect(card(page, name).getByTestId("conn-edit")).toBeVisible();
  } finally {
    await api(`${baseURL}/api/db/connections`, { method: "DELETE", json: { name }, headers, ok: false });
  }
});

// req: connect, edit, form
// req: connect, edit, saved
test("edit reopens the form on the saved values", async ({ page, seeds }) => {
  const seed = await seeds.duckdb();
  await connect(page, DUCK, seed);
  await openConnect(page);
  await card(page, DUCK.id).getByTestId("conn-edit").click();
  await expect(page.getByTestId("duckdb-form")).toContainText("Edit DuckDB connection");
  await expect(page.getByTestId("duck-name")).toHaveValue(DUCK.id);
  await expect(page.getByTestId("duck-name")).toHaveAttribute("readonly", "");
  await expect(page.getByTestId("duck-path")).toHaveValue(seed);
  await expect(page.getByTestId("conn-session-only")).toHaveCount(0);

  // Re-saving under the same name replaces the config: the explorer now
  // lists the other file's extra tables.
  await page.getByTestId("duck-path").fill(await seeds.duckdbLongNames());
  await page.getByTestId("duck-connect").click();
  await expect(page).toHaveURL(/\/explorer/);
  await expect(page.getByTestId("explorer-table")).toHaveCount(3);
  await openConnect(page);
  await expect(card(page, DUCK.id)).toHaveCount(1);
});

// req: connect, read only, saved
test("read-only is saved with the connection and can be switched off", async ({ duckPage: page }) => {
  const reopen = async () => {
    await openConnect(page);
    await card(page, DUCK.id).getByTestId("conn-edit").click();
    await expect(page.getByTestId("duckdb-form")).toBeVisible();
  };
  await reopen();
  await page.getByTestId("conn-read-only").check();
  await page.getByTestId("duck-connect").click();
  await expect(page).toHaveURL(/\/explorer/);
  await reopen();
  await expect(page.getByTestId("conn-read-only")).toBeChecked();
  // Re-saving without touching the box keeps it on.
  await page.getByTestId("duck-connect").click();
  await expect(page).toHaveURL(/\/explorer/);
  await reopen();
  await expect(page.getByTestId("conn-read-only")).toBeChecked();
  await page.getByTestId("conn-read-only").uncheck();
  await page.getByTestId("duck-connect").click();
  await expect(page).toHaveURL(/\/explorer/);
  await reopen();
  await expect(page.getByTestId("conn-read-only")).not.toBeChecked();
});

// req: connect, delete, confirm
test("delete drops the card and disconnects", async ({ duckPage: page }) => {
  await openConnect(page);
  page.once("dialog", (d) => d.dismiss());
  await card(page, DUCK.id).getByTestId("conn-delete").click();
  await expect(card(page, DUCK.id)).toHaveCount(1);
  page.once("dialog", (d) => d.accept());
  await card(page, DUCK.id).getByTestId("conn-delete").click();
  await expect(card(page, DUCK.id)).toHaveCount(0);
  await expect(page.getByTestId("connection-status")).toHaveCount(0);
});

// req: connect, lock, card
// req: connect, lock, edit
// req: connect, lock, delete
// req: connect, lock, asks
test("a locked connection edits and deletes with its passphrase", async ({ duckPage: page }) => {
  await openConnect(page);
  const c = card(page, DUCK.id);
  await c.getByTestId("conn-lock").click();
  await answerPrompt(page, PASSPHRASE);
  await expect(c).toHaveAttribute("data-locked", "true");

  // Off the connection and without its token, the tab is asked before the
  // form opens.
  await page.getByTestId("connection-status").click();
  await page.getByTestId("disconnect").click();
  await expect(page.getByTestId("connection-status")).toHaveCount(0);
  await page.evaluate(() => sessionStorage.removeItem("qv_token"));
  await page.reload({ waitUntil: "networkidle" });
  await expect(page.getByTestId("connect-page")).toBeVisible();
  await c.getByTestId("conn-edit").click();
  await answerPrompt(page, "wrong");
  await expect(page.getByTestId("passphrase-error")).toContainText("wrong passphrase");
  await answerPrompt(page, PASSPHRASE);
  await expect(page.getByTestId("duckdb-form")).toContainText("Edit DuckDB connection");
  await page.getByTestId("form-back").click();

  // Deleting takes the passphrase in place of the confirm.
  await c.getByTestId("conn-delete").click();
  await expect(page.getByTestId("passphrase-prompt")).toContainText(`Delete ${DUCK.id}?`);
  await answerPrompt(page, PASSPHRASE);
  await expect(c).toHaveCount(0);
});

// req: connect, lock, card
// req: connect, lock, agent
// req: connect, lock, rest
// req: connect, lock, tab
// req: connect, lock, asks
// req: connect, lock, remove
test("locked connection keeps the agent out", async ({ duckPage: page, baseURL }) => {
  const sessionId = await armRemote(page);
  const mcp = (tool: string, args: Record<string, unknown>) => mcpCall(baseURL!, tool, { session_id: sessionId, ...args });
  expect((await mcp("run_query", { query: "SELECT count(*) FROM items" })).ok).toBeTruthy();

  // Lock the connection from its card. The locking tab stays unlocked.
  await openConnect(page);
  let c = page.getByTestId("conn-card").filter({ hasText: DUCK.id }).first();
  await c.getByTestId("conn-lock").click();
  await answerPrompt(page, PASSPHRASE);
  await expect(c).toHaveAttribute("data-locked", "true");

  // The agent: MCP tools and the REST surface alike, with the session id only.
  expect(await mcp("run_query", { query: "SELECT 1" })).toEqual({ ok: false, message: "connection is locked" });
  expect(await mcp("push_dashboard", { html: "<p>agent</p>", queries: { q: "SELECT 1" } })).toMatchObject({
    pushed: false,
    message: "connection is locked",
  });
  const info = await mcp("session_info", {});
  expect(info).toMatchObject({ connected: true, locked: true, tables: [] });
  for (const key of ["connection", "type", "database", "databases", "root"]) expect(info).not.toHaveProperty(key);
  const r = await api(`${baseURL}/api/db/query`, {
    json: { query: "SELECT 1" },
    headers: { "X-QV-Session": sessionId },
    ok: false,
  });
  expect(r.status).toBe(403);
  expect(r.body.message).toBe("connection is locked");

  // This tab holds the token: reopening asks nothing, querying works, and a
  // reload keeps it.
  await c.click();
  await expect(page).toHaveURL(/\/explorer/); // a ready DuckDB connection lands there
  await expect(page.getByTestId("passphrase-prompt")).toHaveCount(0);
  const frame = await openNewQuery(page);
  await executeSql(page, "SELECT count(*) AS n FROM items");
  await expect(frame.getByTestId("qv-results").locator("thead th")).toContainText(["n"]);
  await page.reload({ waitUntil: "networkidle" });
  await expect(page.getByTestId("passphrase-prompt")).toHaveCount(0);
  await expect(page.getByTestId("connection-status")).toContainText(DUCK.id);

  // A tab without the token is asked; a wrong passphrase is refused.
  await page.evaluate(() => sessionStorage.removeItem("qv_token"));
  await page.reload({ waitUntil: "networkidle" });
  await answerPrompt(page, "wrong");
  await expect(page.getByTestId("passphrase-error")).toContainText("wrong passphrase");
  await answerPrompt(page, PASSPHRASE);
  await expect(page.getByTestId("passphrase-prompt")).toHaveCount(0);
  await expect(page.getByTestId("connection-status")).toContainText(DUCK.id);

  // Removing the lock lets the agent back in.
  await openConnect(page);
  c = page.getByTestId("conn-card").filter({ hasText: DUCK.id }).first();
  await c.getByTestId("conn-lock").click();
  await answerPrompt(page, PASSPHRASE);
  await expect(c).toHaveAttribute("data-locked", "false");
  expect((await mcp("run_query", { query: "SELECT 1" })).ok).toBeTruthy();
});

// req: connect, files, paths
// req: connect, agent, add
// req: connect, agent, use
test("the agent opens a DuckDB file inside AGENT_FILE_PATHS, and only there", async ({ page, context, seeds, baseURL }, testInfo) => {
  test.skip(Boolean(process.env.BASE_URL), "needs a backend this suite starts, which sets AGENT_FILE_PATHS");
  const outside = testInfo.outputPath("outside.duckdb");
  const inside = join(AGENT_DIR, `sales-${uid()}.duckdb`);
  for (const path of [outside, inside]) copyFileSync(await seeds.duckdb(), path);
  try {
    const name = `agent-duck-${uid()}`;
    const add = (path: string) => mcpCall(baseURL!, "add_connection", { name, type: "duckdb", config: { path } });
    expect(await add(outside)).toMatchObject({ ok: false });
    expect(await add(inside)).toMatchObject({ ok: true });
    // Added on no session: a tab of the agent's own opens on it by name.
    const made = await mcpCall(baseURL!, "new_explorer", { session_name: "sales", connection: name, table: "items" });
    expect(made).toMatchObject({ ok: true });
    const tab = await context.newPage();
    await tab.goto(made.url as string);
    await expect(tab.getByTestId("explorer-output")).toContainText("gamma");
    // The user's own tab on the outside file: arming it does not hand the file over.
    await connect(page, DUCK, outside);
    const session_id = await armRemote(page);
    const refused = { ok: false, message: expect.stringContaining("AGENT_FILE_PATHS") };
    expect(await mcpCall(baseURL!, "run_query", { session_id, query: "SELECT * FROM items" })).toEqual(refused);
    expect(await mcpCall(baseURL!, "run_script", { session_id, script: "DROP TABLE items" })).toEqual(refused);
  } finally {
    rmSync(inside, { force: true });
  }
});

// req: connect, files, folder
// req: connect, agent, add, read only
// req: query, files, duckdb, folder
// req: scripts, files, folder, limited
test("the agent shows a Markdown file live from a folder it adds, and nothing past it", async ({ page, context, baseURL }, testInfo) => {
  test.skip(Boolean(process.env.BASE_URL), "needs a backend this suite starts, which sets AGENT_FILE_PATHS");
  const folder = mkdtempSync(join(AGENT_DIR, "notes-"));
  const secret = testInfo.outputPath("secret.md");
  writeFileSync(secret, "TOP SECRET");
  writeFileSync(join(folder, "STATUS.md"), "On track");
  const name = `agent-notes-${uid()}`;
  const mcp = (tool: string, args: Record<string, unknown>) => mcpCall(baseURL!, tool, args);
  const read = (path: string) => `SELECT content FROM read_text('${path}')`;
  try {
    const copy = (path: string) => `COPY (SELECT 1 AS n) TO '${path}'`;
    const inside = join(folder, "out.csv");
    const outside = testInfo.outputPath("out.csv");
    // The user's own, not read-only, writes in the folder and nowhere else.
    await connect(page, DUCK, folder);
    const mine = await armRemote(page);
    await mcp("run_script", { session_id: mine, script: copy(outside) });
    expect(existsSync(outside)).toBe(false);
    await mcp("run_script", { session_id: mine, script: copy(inside) });
    expect(existsSync(inside)).toBe(true);
    rmSync(inside);

    expect(await mcp("add_connection", { name, type: "duckdb", config: { path: folder } })).toMatchObject({ ok: true });
    const made = await mcp("new_dashboard", {
      session_name: "status",
      connection: name,
      html: '<p data-qv-query="status" data-qv-column="content"></p>',
      queries: { status: read(join(folder, "STATUS.md")) },
    });
    expect(made).toMatchObject({ ok: true });
    const tab = await context.newPage();
    await tab.goto(made.url as string);
    await expect(dashboardFrame(tab).locator("p")).toHaveText("On track");
    // Saved, so that a reload runs it again.
    tab.once("dialog", (d) => d.accept(name));
    await tab.getByTestId("dashboard-save").click();
    await expect(tab.getByTestId("dashboard-select")).toHaveValue(name);
    writeFileSync(join(folder, "STATUS.md"), "Delayed");
    await tab.reload();
    await expect(dashboardFrame(tab).locator("p")).toHaveText("Delayed");

    const session_id = made.session_id;
    for (const path of [secret, join(folder, "..", "x.md"), "STATUS.md"])
      expect(await mcp("run_query", { session_id, query: read(path) })).toMatchObject({ ok: false });
    // The agent's own connection writes nothing, the folder included.
    const denied = await mcp("run_script", { session_id, script: copy(inside) });
    expect(JSON.stringify(denied)).toContain("read-only");
    expect(existsSync(inside)).toBe(false);
  } finally {
    await mcp("remove_connection", { name });
    rmSync(folder, { recursive: true, force: true });
  }
});

// req: connect, link, fills
// req: connect, link, host
// req: connect, link, spent
test("a link fills the new-connection form, leaving host and password to type", async ({ page }) => {
  const name = `linked-${uid()}`;
  const typed = "host=db.example.internal&password=x"; // never read from a link
  await page.goto(`/connect?new=postgres&name=${name}&port=6543&username=reporting&${typed}`);
  await expect(page.getByTestId("postgres-form")).toBeVisible();
  await expect(page.getByTestId("pg-name")).toHaveValue(name);
  await expect(page.getByTestId("pg-port")).toHaveValue("6543");
  await expect(page.getByTestId("pg-username")).toHaveValue("reporting");
  await expect(page.getByTestId("pg-host")).toHaveValue("");
  await expect(page.getByTestId("pg-password")).toHaveValue("");
  // The link is spent once read: a reload shows the cards, not the form again.
  await expect(page).toHaveURL(/\/connect$/);

  await page.goto("/connect?new=clickhouse&database=sales_reporting");
  await expect(page.getByTestId("ch-database")).toHaveValue("sales_reporting");
  await page.goto("/connect?new=duckdb&path=/data/sales.duckdb");
  await expect(page.getByTestId("duck-path")).toHaveValue("/data/sales.duckdb");
});

// req: connect, add, replace
test("a new connection under a saved name asks before replacing it", async ({ page, seeds }) => {
  const name = `taken-${uid()}`;
  const path = await seeds.duckdb();
  const fill = async () => {
    await startNewConnection(page, "duckdb");
    await page.getByTestId("duck-name").fill(name);
    await page.getByTestId("duck-path").fill(path);
  };
  await openConnect(page);
  await fill();
  await page.getByTestId("duck-connect").click();
  await expect(page.getByTestId("duckdb-form")).toHaveCount(0);

  await openConnect(page);
  await expect(card(page, name)).toBeVisible();
  await fill();
  let asked = "";
  page.once("dialog", (d) => {
    asked = d.message();
    void d.dismiss();
  });
  await page.getByTestId("duck-connect").click();
  await expect.poll(() => asked).toContain(name);
  await expect(page.getByTestId("duckdb-form")).toBeVisible(); // dismissed: still on the form
  page.once("dialog", (d) => d.accept());
  await page.getByTestId("duck-connect").click();
  await expect(page.getByTestId("duckdb-form")).toHaveCount(0);
});

// req: connect, add, test
// req: connect, add, back
test("Test connection and the way back save nothing", async ({ page, seeds }) => {
  const name = `tested-${uid()}`;
  await openConnect(page);
  await startNewConnection(page, "duckdb");
  await page.getByTestId("duck-name").fill(name);
  await page.getByTestId("duck-path").fill(await seeds.duckdb());
  await page.getByTestId("duck-test").click();
  await expect(page.getByTestId("duck-result")).toHaveAttribute("data-ok", "true");
  await page.getByTestId("form-back").click();
  await page.reload({ waitUntil: "networkidle" });
  await expect(page.getByTestId("new-conn-duckdb").or(page.getByTestId("new-menu-toggle")).first()).toBeVisible();
  await expect(card(page, name)).toHaveCount(0);
  await expect(page.getByTestId("connection-status")).toHaveCount(0);
});

// req: connect, drivers, sqlite
// req: connect, drivers, file
test("sqlite wants an existing file, and opens it without a picker", async ({ page, seeds }, testInfo) => {
  const missing = testInfo.outputPath("missing.db");
  await openConnect(page);
  await startNewConnection(page, "sqlite");
  await page.getByTestId("sq-name").fill(`lite-${uid()}`);
  const result = page.getByTestId("sq-result");
  await page.getByTestId("sq-path").fill(":memory:");
  await page.getByTestId("sq-connect").click();
  await expect(result).toContainText("in-memory SQLite isn't supported");
  await page.getByTestId("sq-path").fill(missing);
  await page.getByTestId("sq-test").click();
  await expect(result).toContainText("unable to open");
  expect(existsSync(missing)).toBe(false);
  await page.getByTestId("sq-path").fill(await seeds.sqlite());
  await page.getByTestId("sq-connect").click();
  await expect(page).toHaveURL(/\/explorer/);
  await expect(page.getByTestId("db-picker")).toHaveCount(0);
});

// req: connect, open, failed
test("a card that fails to open says why under the cards", async ({ page, seeds, baseURL }) => {
  await seeds.testDb();
  const name = `gone-${uid()}`;
  const database = `${chDb()}_gone`;
  await chExec(`CREATE DATABASE IF NOT EXISTS ${database}`);
  try {
    await openConnect(page);
    const config = { host: CH_HOST, port: CH_PORT, username: CH_USER, password: CH_PASSWORD, database };
    const headers = { "X-QV-Session": `other-${uid()}` };
    const made = await api(`${baseURL}/api/db/connect`, { json: { type: "clickhouse", name, ...config }, headers });
    expect(made.body.ok, made.body.message).toBe(true);
    await page.reload({ waitUntil: "networkidle" });
    await chExec(`DROP DATABASE ${database}`);
    await card(page, name).click();
    await expect(page.getByTestId("connect-error")).toContainText(database);
  } finally {
    await chExec(`DROP DATABASE IF EXISTS ${database}`);
    await api(`${baseURL}/api/db/connections`, { method: "DELETE", json: { name }, ok: false });
  }
});

// req: connect, session only, add
test("a session-only connection is this session's alone", async ({ page, seeds, baseURL }) => {
  const name = `mine-${uid()}`;
  await openConnect(page);
  await startNewConnection(page, "duckdb");
  await page.getByTestId("duck-name").fill(name);
  await page.getByTestId("duck-path").fill(await seeds.duckdb());
  await page.getByTestId("conn-session-only").check();
  await page.getByTestId("duck-connect").click();
  await expect(page).toHaveURL(/\/explorer/);
  const names = async (sid: string) => {
    const r = await api(`${baseURL}/api/db/connections`, { headers: { "X-QV-Session": sid } });
    return r.body.connections.map((c: { name: string }) => c.name);
  };
  expect(await names(await sessionId(page))).toContain(name);
  expect(await names(`other-${uid()}`)).not.toContain(name);
});

// req: connect, agent, badge
// req: connect, agent, refresh
// req: connect, agent, metadata
test("the agent's connection appears on an armed tab, badged, without its credentials", async ({ page, seeds, baseURL }) => {
  await connect(page, CH, await seeds.testDb());
  await openConnect(page);
  const sid = await armRemote(page);
  const name = `agent-${uid()}`;
  const config = { host: CH_HOST, port: Number(CH_PORT), username: CH_USER, password: CH_PASSWORD };
  const mcp = (tool: string, args: Record<string, unknown>) => mcpCall(baseURL!, tool, args);
  expect(await mcp("add_connection", { name, type: "clickhouse", config })).toMatchObject({ ok: true });
  try {
    await expect(card(page, name)).toContainText("agent");
    await expect(card(page, CH.id)).not.toContainText("agent");
    const { connections } = await mcp("list_connections", { session_id: sid });
    expect(connections.map((c: { name: string }) => c.name)).toContain(name);
    for (const c of connections)
      for (const key of ["config", "host", "username", "password"]) expect(c).not.toHaveProperty(key);
  } finally {
    await mcp("remove_connection", { name });
  }
  await expect(card(page, name)).toHaveCount(0);
});

// req: connect, delete, sessions
test("deleting a connection disconnects the other sessions on it", async ({ page, seeds, baseURL }) => {
  const name = `shared-${uid()}`;
  await openConnect(page);
  const made = await api(`${baseURL}/api/sessions/select`, { json: { tab: uid() } });
  const other = { "X-QV-Session": made.body.session.id as string };
  await api(`${baseURL}/api/db/connect`, { json: { type: "duckdb", name, path: await seeds.duckdb() }, headers: other });
  expect((await api(`${baseURL}/api/session`, { headers: other })).body.connected).toBe(true);
  await page.reload({ waitUntil: "networkidle" });
  page.once("dialog", (d) => d.accept());
  await card(page, name).getByTestId("conn-delete").click();
  await expect(card(page, name)).toHaveCount(0);
  expect((await api(`${baseURL}/api/session`, { headers: other })).body.connected).toBe(false);
});

for (const c of [DUCK, caseById("sqlite")]) {
  // req: query, files, duckdb
  // req: query, files, sqlite
  test(`a query reaches no file but its own [${c.id}]`, async ({ page, seeds, baseURL }, testInfo) => {
    await connect(page, c, await seeds[c.seed]());
    const session_id = await armRemote(page);
    const other = testInfo.outputPath("other.db");
    const attach = await mcpCall(baseURL!, "run_query", { session_id, query: `ATTACH '${other}' AS x` });
    expect(attach.ok).toBe(false);
    expect(existsSync(other)).toBe(false);
    if (c !== DUCK) return;
    const secret = testInfo.outputPath("secret.txt");
    writeFileSync(secret, "top secret");
    const read = await mcpCall(baseURL!, "run_query", { session_id, query: `SELECT * FROM read_text('${secret}')` });
    expect(read).toMatchObject({ ok: false, message: expect.stringContaining("Permission") });
  });
}

// --- Environment connections (docs/user_guide/connect.md#environment-connections) ---

/** `QV_CONNECTION_<n>_*` for a DuckDB file connection named `name`. */
const envConnection = (n: number, name: string, path: string) => ({
  [`QV_CONNECTION_${n}_NAME`]: name,
  [`QV_CONNECTION_${n}_TYPE`]: "duckdb",
  [`QV_CONNECTION_${n}_PATH`]: path,
});

/** A page of its own on an app the test started: the `context` fixture's
 * pages carry a session of the worker's app. */
const pageOn = async (browser: Browser, url: string): Promise<Page> =>
  (await browser.newContext({ baseURL: url })).newPage();

// One start to save a connection, one on the variables: `dup` clashes with it, `from_env` does not.
// req: connect, env, variables
// req: connect, env, card
// req: connect, env, clash
test("Environment connections: an env badge and no controls, a warning on a clash", async ({ browser, seeds }) => {
  const seed = await seeds.duckdb();
  const dataDir = mkdtempSync(join(tmpdir(), "qv-e2e-env-"));
  try {
    const first = await startApp({}, dataDir);
    try {
      const page = await pageOn(browser, first.url);
      await openConnect(page);
      const headers = { "X-QV-Session": await sessionId(page) };
      await api(`${first.url}/api/db/connect`, { json: { type: "duckdb", name: "dup", path: seed }, headers });
      await page.context().close();
    } finally {
      await first.stop();
    }
    const second = await startApp({ ...envConnection(0, "dup", seed), ...envConnection(1, "from_env", seed) }, dataDir);
    try {
      const page = await pageOn(browser, second.url);
      await openConnect(page);
      await expect(card(page, "dup")).toHaveCount(1);
      await expect(card(page, "dup").getByTestId("conn-env-badge")).toHaveCount(0);
      await expect(card(page, "dup").getByTestId("conn-env-skipped")).toHaveAttribute(
        "title",
        "QV_CONNECTION_0_NAME has this name and was skipped; rename or delete one of them and restart",
      );
      const env = card(page, "from_env");
      await expect(env.getByTestId("conn-env-badge")).toHaveText("env");
      for (const control of ["conn-save", "conn-edit", "conn-lock", "conn-delete"])
        await expect(env.getByTestId(control)).toHaveCount(0);
      await env.click();
      await expect(page.getByTestId("connection-status")).toContainText("from_env");
      await page.context().close();
    } finally {
      await second.stop();
    }
  } finally {
    rmSync(dataDir, { recursive: true, force: true });
  }
});
