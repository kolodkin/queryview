import {
  CH,
  CH_HOST,
  CH_PASSWORD,
  CH_PORT,
  CH_USER,
  api,
  armRemote,
  chDb,
  connect,
  expect,
  mcpCall,
  openNewQuery,
  saveClickhouse,
  sessionId,
  test,
  uid,
} from "./fixtures";

// req: user_guide/mcp/no-switch
test("the agent never switches the user's session", async ({ page, seeds, baseURL }) => {
  await seeds.testDb();
  await connect(page, CH, chDb());
  const sid = await armRemote(page);
  const other = await saveClickhouse(baseURL!);

  // A push naming another connection on the user's session is refused...
  const pushed = await mcpCall(baseURL!, "push_script", { session_id: sid, sql: "SELECT 1", connection: other.name });
  expect(pushed).toMatchObject({ ok: false, message: "only the agent's own tabs change connection" });
  // ...while a run naming it reads there and leaves the session as it was.
  const ran = await mcpCall(baseURL!, "run_sql", { session_id: sid, sql: "SELECT 42 AS answer", connection: other.name, database: chDb() });
  expect(ran).toMatchObject({ ok: true, database: chDb() });
  expect(JSON.stringify(ran)).toContain("42");
  await page.reload();
  await expect(page.getByTestId("connection-status")).toContainText(`clickhouse · ${chDb()}`);
  await other.drop();
});

// req: architecture/mcp/open-explorer
test("mcp open_explorer browses the table", async ({ page, seeds, baseURL }) => {
  await seeds.testDb();
  await connect(page, CH, chDb());
  await openNewQuery(page);
  const sid = await armRemote(page);

  const out = await mcpCall(baseURL!, "open_explorer", { session_id: sid, database: chDb(), table: "items" });
  expect(out.ok).toBe(true);

  // The browser left the dashboard for the Explorer, browsing the table.
  await expect(page).toHaveURL(/\/explorer\?table=items&connection=/);
  await expect(page.getByTestId("agent-toast")).toContainText("Agent opened the Explorer");
  await expect(page.getByTestId("explorer-output")).toContainText("gamma");

  // A table the database doesn't list is refused before anything is pushed.
  const missing = await mcpCall(baseURL!, "open_explorer", { session_id: sid, database: chDb(), table: "nope" });
  expect(missing).toEqual({ ok: false, message: `no table "nope" in ${chDb()}`, database: chDb() });
});

// req: user_guide/mcp/tabs
test("mcp new_script opens a session of the agent's own at its link", async ({ page, context, seeds, baseURL }) => {
  await seeds.testDb();
  await connect(page, CH, chDb()); // the user's own tab, untouched below
  const mine = await sessionId(page);
  const saved = await saveClickhouse(baseURL!);
  const name = saved.name;

  // One call opens the tab on a connection and queues the script before anyone opens the link.
  const made = await mcpCall(baseURL!, "new_script", {
    session_name: "orders",
    sql: "SELECT 42 AS answer",
    connection: name,
    database: chDb(),
    run: true,
  });
  expect(made).toMatchObject({ ok: true, message: "queued for the tab", url: `${baseURL}/?session=${made.session_id}` });
  const sid = made.session_id as string;
  expect(sid).not.toBe(mine);

  // Opening the link shows the tab, armed, with the script run.
  const tab = await context.newPage();
  await tab.goto(made.url as string);
  await expect(tab.getByTestId("scripts-input")).toHaveValue("SELECT 42 AS answer");
  await expect(tab.getByTestId("scripts-output")).toContainText("42");
  // The link's parameter is gone; the connection's are kept.
  await expect(tab).toHaveURL(new RegExp(`/scripts\\?connection=${name}&db=${chDb()}$`));
  expect(await sessionId(tab)).toBe(sid);
  await expect(tab.getByTestId("session-switcher")).toContainText("Agent › orders");
  await expect(tab).toHaveTitle(/Agent › orders/);

  // A later push lands in the open tab; the user's own editor was never touched.
  const again = await mcpCall(baseURL!, "push_script", { session_id: sid, sql: "SELECT 7 AS answer" });
  expect(again).toMatchObject({ ok: true, message: "delivered" });
  await expect(tab.getByTestId("scripts-input")).toHaveValue("SELECT 7 AS answer");
  await page.getByTestId("nav-scripts").click();
  await expect(page.getByTestId("scripts-input")).toHaveValue("");
  await saved.drop();
});

// req: user_guide/mcp/arming
test("a blocked clipboard shows the prompt in the toast", async ({ page, seeds }) => {
  await seeds.testDb();
  await connect(page, CH, chDb());
  await page.evaluate(() => {
    navigator.clipboard.writeText = () => Promise.reject(new Error("blocked"));
  });
  const sid = await armRemote(page);
  await expect(page.getByTestId("agent-toast")).toContainText(`Agent access enabled: Use the queryview mcp to connect to session "${sid}"`);
});

// req: user_guide/mcp/arming
test("a channel that cannot open leaves the session unarmed", async ({ page, seeds }) => {
  await seeds.testDb();
  await connect(page, CH, chDb());
  await page.route("**/api/remote/events*", (route) => route.abort());
  const toggle = page.getByTestId("agent-toggle");
  await toggle.click();
  await expect(page.getByTestId("agent-toast")).toContainText("Agent access failed");
  await expect(toggle).toHaveAttribute("aria-pressed", "false");
});
