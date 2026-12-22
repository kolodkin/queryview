// Saved cards edit and delete, and passphrase-locked connections: the tab that
// knows the passphrase keeps working, the agent is refused on every path, and a
// lock survives a reload but asks again in a fresh tab
// (docs/user_guide/connect.md#locked-connections).
import { copyFileSync, rmSync } from "node:fs";
import { join } from "node:path";
import type { Page } from "@playwright/test";
import {
  AGENT_DIR,
  DUCK,
  api,
  armRemote,
  connCard as card,
  connect,
  expect,
  mcpCall,
  openConnect,
  openNewQuery,
  startNewConnection,
  sessionId,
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

// req: user_guide/connect/save-session-connection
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
  await page.waitForURL("**/explorer");
  await expect(page.getByTestId("explorer-table")).toHaveCount(3);
  await openConnect(page);
  await expect(card(page, DUCK.id)).toHaveCount(1);
});

// req: user_guide/connect/read-only
test("read-only is saved with the connection and can be switched off", async ({ page, seeds }) => {
  await connect(page, DUCK, await seeds.duckdb(), true);
  const reopen = async () => {
    await openConnect(page);
    await card(page, DUCK.id).getByTestId("conn-edit").click();
    await expect(page.getByTestId("duckdb-form")).toBeVisible();
  };
  await reopen();
  await expect(page.getByTestId("conn-read-only")).toBeChecked();
  // Re-saving without touching the box keeps it on.
  await page.getByTestId("duck-connect").click();
  await page.waitForURL("**/explorer");
  await reopen();
  await expect(page.getByTestId("conn-read-only")).toBeChecked();
  await page.getByTestId("conn-read-only").uncheck();
  await page.getByTestId("duck-connect").click();
  await page.waitForURL("**/explorer");
  await reopen();
  await expect(page.getByTestId("conn-read-only")).not.toBeChecked();
});

test("delete drops the card and disconnects", async ({ page, seeds }) => {
  await connect(page, DUCK, await seeds.duckdb());
  await openConnect(page);
  page.once("dialog", (d) => d.dismiss());
  await card(page, DUCK.id).getByTestId("conn-delete").click();
  await expect(card(page, DUCK.id)).toHaveCount(1);
  page.once("dialog", (d) => d.accept());
  await card(page, DUCK.id).getByTestId("conn-delete").click();
  await expect(card(page, DUCK.id)).toHaveCount(0);
  await expect(page.getByTestId("connection-status")).toHaveCount(0);
});

test("a locked connection edits and deletes with its passphrase", async ({ page, seeds }) => {
  await connect(page, DUCK, await seeds.duckdb());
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

// req: user_guide/connect/locked-hidden-from-agent, user_guide/creds/locked-until-unlocked
test("locked connection keeps the agent out", async ({ page, seeds, baseURL }) => {
  await connect(page, DUCK, await seeds.duckdb());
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
  await page.waitForURL("**/explorer"); // a ready DuckDB connection lands there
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

// req: user_guide/connect/agent-file-paths, user_guide/connect/agent-connections
test("the agent opens a DuckDB file inside AGENT_FILE_PATHS, and only there", async ({ context, seeds, baseURL }) => {
  test.skip(Boolean(process.env.BASE_URL), "needs a backend this suite starts, which sets AGENT_FILE_PATHS");
  const outside = await seeds.duckdb();
  const inside = join(AGENT_DIR, `sales-${uid()}.duckdb`);
  copyFileSync(outside, inside);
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
  } finally {
    rmSync(inside, { force: true });
  }
});

// req: user_guide/connect/link-fills-form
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
});

// req: user_guide/connect/replace-asks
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
