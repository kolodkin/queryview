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

// req: mcp, session, never switched
test("the agent never switches the user's session", async ({ page, seeds, baseURL }) => {
  await seeds.testDb();
  await connect(page, CH, chDb());
  const sid = await armRemote(page);
  const other = await saveClickhouse(baseURL!);

  // A run naming another connection reads there and leaves the session as it was.
  const ran = await mcpCall(baseURL!, "run_query", { session_id: sid, query: "SELECT 42 AS answer", connection: other.name, database: chDb() });
  expect(ran).toMatchObject({ ok: true, database: chDb() });
  expect(JSON.stringify(ran)).toContain("42");
  await page.reload();
  await expect(page.getByTestId("connection-status")).toContainText(`clickhouse · ${chDb()}`);
  await other.drop();
});

// req: explorer, agent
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

// req: mcp, tab, opens
// req: mcp, tab, link
// req: mcp, tab, named
// req: mcp, tab, later push
test("mcp push_script with a session_name opens a session of the agent's own at its link", async ({ page, context, seeds, baseURL }) => {
  await seeds.testDb();
  await connect(page, CH, chDb()); // the user's own tab, untouched below
  const mine = await sessionId(page);
  const saved = await saveClickhouse(baseURL!);
  const name = saved.name;

  // One call opens the tab on a connection and queues the script before anyone opens the link.
  const made = await mcpCall(baseURL!, "push_script", {
    session_name: "orders",
    script: "SELECT 42 AS answer",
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
  const again = await mcpCall(baseURL!, "push_script", { session_id: sid, script: "SELECT 7 AS answer" });
  expect(again).toMatchObject({ ok: true, message: "delivered" });
  await expect(tab.getByTestId("scripts-input")).toHaveValue("SELECT 7 AS answer");
  await page.getByTestId("nav-scripts").click();
  await expect(page.getByTestId("scripts-input")).toHaveValue("");
  await saved.drop();
});

// req: mcp, arm, blocked clipboard
test("a blocked clipboard shows the prompt in the toast", async ({ page, seeds }) => {
  await seeds.testDb();
  await connect(page, CH, chDb());
  await page.evaluate(() => {
    navigator.clipboard.writeText = () => Promise.reject(new Error("blocked"));
  });
  const sid = await armRemote(page);
  await expect(page.getByTestId("agent-toast")).toContainText(`Agent access enabled: Use the queryview mcp to connect to session "${sid}"`);
});

// req: mcp, arm, failed
test("a channel that cannot open leaves the session unarmed", async ({ page, seeds }) => {
  await seeds.testDb();
  await connect(page, CH, chDb());
  await page.route("**/api/remote/events*", (route) => route.abort());
  const toggle = page.getByTestId("agent-toggle");
  await toggle.click();
  await expect(page.getByTestId("agent-toast")).toContainText("Agent access failed");
  await expect(toggle).toHaveAttribute("aria-pressed", "false");
});
