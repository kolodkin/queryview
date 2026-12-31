// Sessions survive a refresh, are one-per-tab, and are switchable. Uses DuckDB
// throughout: it needs no server, so these run anywhere the SPA does.
import { CH, DUCK, api, chDb, connect, expect, openConnect, sessionId, startNewConnection, tableRow, test as base, uid } from "./fixtures";

/** An earlier test's session: named, state saved, then released by its closing
 * tab, so it is the last named session, unheld — what a new tab
 * resumes. Listed before `page`, so it exists when `context` seeds this test's. */
const test = base.extend<{ leftBehind: string }>({
  leftBehind: async ({ baseURL }, use) => {
    const tab = `e2e-${crypto.randomUUID()}`;
    const sid = (await api(`${baseURL}/api/sessions/attach`, { json: { tab } })).body.session.id;
    await api(`${baseURL}/api/sessions/${sid}`, { method: "PATCH", json: { label: "left behind" } });
    const ui = { scripts: { sql: "SELECT 'left behind'" } };
    await api(`${baseURL}/api/sessions/release`, { json: { tab, session_id: sid, ui } });
    await use(sid);
    await api(`${baseURL}/api/sessions/${sid}`, { method: "DELETE", ok: false });
  },
});

// req: session, remember, page
// req: session, refresh, same
test("refresh keeps the page you were on", async ({ duckPage: page }) => {
  await page.getByTestId("nav-explorer").click();
  await expect(page).toHaveURL(/\/explorer/);
  await page.waitForTimeout(600);

  await page.reload({ waitUntil: "networkidle" });

  await expect(page).toHaveURL(/\/explorer/);
});

// req: app, landing, picked
test("a page picked just as the session is restored wins over the landing page", async ({ page }) => {
  // Click in the instant the attach reply is read, before the app renders on it.
  await page.addInitScript(() => {
    const json = Response.prototype.json;
    Response.prototype.json = async function () {
      const body = await json.call(this);
      if (this.url.endsWith("/api/sessions/attach") && location.pathname === "/")
        document.querySelector<HTMLElement>('[data-testid="nav-dashboard"]')!.click();
      return body;
    };
  });
  await page.goto("/");
  await expect(page.getByTestId("dashboard-select")).toBeVisible();
  await expect(page).toHaveURL(/\/dashboard/);
});

// req: session, refresh, own
test("a second tab gets its own session", async ({ duckPage: page, context }) => {
  // The first tab holds its session, so a new tab starts a fresh one rather
  // than showing the same state twice.
  const first = await sessionId(page);

  const second = await context.newPage();
  try {
    await second.goto("/", { waitUntil: "networkidle" });
    expect(await sessionId(second)).not.toBe(first);
  } finally {
    await second.close();
  }
});

// req: session, claim, greyed out
// req: session, claim, take back
test("a tab whose session is taken greys out until it takes it back", async ({ duckPage: page, baseURL }) => {
  // A backgrounded tab's claim can lapse and another tab take its session.
  // The tab must say so instead of silently moving to some other session.
  const sid = await sessionId(page);
  const other = `e2e-thief-${crypto.randomUUID()}`;
  await api(`${baseURL}/api/sessions/select`, { json: { tab: other, id: sid, force: true } });
  try {
    // The next heartbeat finds it taken.
    await expect(page.getByTestId("session-taken")).toBeVisible();

    await page.getByTestId("session-take-over").click();

    await expect(page.getByTestId("session-taken")).toHaveCount(0);
    await expect(page.getByTestId("connection-status")).toContainText("duckdb");
    expect(await sessionId(page)).toBe(sid);
  } finally {
    await api(`${baseURL}/api/sessions/release`, { json: { tab: other }, ok: false });
  }
});

// req: session, switch, new
test("the switcher opens a new session", async ({ duckPage: page }) => {
  await page.getByTestId("session-switcher").click();
  await expect(page.getByTestId("session-menu")).toBeVisible();

  await page.getByTestId("session-new").click();

  // A brand-new session is disconnected, so it lands on Connect.
  await expect(page.getByTestId("connect-page")).toBeVisible();
  await expect(page.getByTestId("connection-status")).toHaveCount(0);
});

// req: session, name, rename
// req: session, name, pinned
test("a renamed session keeps its name", async ({ duckPage: page }) => {
  await page.getByTestId("session-switcher").click();
  await page.getByTestId("session-rename").click();
  await page.getByTestId("session-rename-input").fill("nightly audit");
  await page.keyboard.press("Enter");

  await expect(page.getByTestId("session-switcher")).toContainText("nightly audit");

  await page.reload({ waitUntil: "networkidle" });

  await expect(page.getByTestId("session-switcher")).toContainText("nightly audit");
});

// req: session, name, unchanged
test("leaving the rename box unchanged does not pin the automatic name", async ({ duckPage: page, baseURL }) => {
  const sid = await sessionId(page);
  await page.getByTestId("session-switcher").click();
  await page.getByTestId("session-rename").click();
  await page.getByTestId("session-rename-input").blur();

  await expect(page.getByTestId("session-rename-input")).toHaveCount(0);
  const row = (await api(`${baseURL}/api/sessions`)).body.sessions.find((r: { id: string }) => r.id === sid);
  expect(row.pinned).toBe(false);
});

// req: session, name, rename
// req: session, name, reserved
test("inline rename: Escape cancels, a reserved name is refused, focus-out saves", async ({ duckPage: page }) => {
  const switcher = page.getByTestId("session-switcher");
  const before = await switcher.textContent();
  await switcher.click();
  await page.getByTestId("session-rename").click();
  await page.getByTestId("session-rename-input").fill("discarded");
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("session-rename-input")).toHaveCount(0);
  await expect(switcher).toHaveText(before!);

  await page.getByTestId("session-rename").click();
  await page.getByTestId("session-rename-input").fill("Session 99");
  await page.keyboard.press("Enter");
  // Refused by the server: the input stays so the name can be fixed.
  await expect(page.getByTestId("session-menu")).toContainText("reserved for unnamed sessions");
  await page.getByTestId("session-rename-input").fill("blurred name");
  await page.getByTestId("session-rename-input").blur();

  await expect(switcher).toContainText("blurred name");
});

// req: session, switch, new
test("each test starts on a fresh session", async ({ leftBehind, page }) => {
  // `context` must seed a brand-new session, not resume the last one another
  // test released along with its saved script.
  await page.goto("/", { waitUntil: "networkidle" });
  expect(await sessionId(page)).not.toBe(leftBehind);
});

// req: session, switch, elsewhere
test("a switch made elsewhere names the new connection", async ({ page, seeds, baseURL }) => {
  // A session connection opened outside this tab shows in the pill and the
  // pill's connection list (no badge: the user added it).
  const seed = await seeds.duckdb();
  await connect(page, DUCK, seed);
  const r = await api(`${baseURL}/api/db/connect`, {
    json: { type: "duckdb", path: seed, name: "side-duck", session: true },
    headers: { "X-QV-Session": await sessionId(page) },
  });
  expect(r.body.ok).toBe(true);

  const status = page.getByTestId("connection-status");
  await expect(status).toContainText("side-duck");
  await expect(page.getByTestId("agent-toast")).toHaveCount(0);
  await status.click();
  const entry = page.locator('[data-testid="pill-conn"][data-conn="side-duck"]');
  await expect(entry).toHaveAttribute("data-active", "true");
  await expect(entry.getByTestId("conn-agent-badge")).toHaveCount(0);
  await expect(page.locator('[data-testid="pill-conn"][data-conn="duckdb"]')).toHaveAttribute("data-active", "false");
});

// req: session, link, url
// req: session, link, explorer
// req: session, link, open
// req: session, link, where
// req: session, link, where ran
test("the explorer URL carries connection, columns, sort and condition, and opens them in a new tab", async ({ duckPage: page, context }) => {
  await page.getByTestId("nav-explorer").click();
  await tableRow(page, "items").click();
  await expect(page.getByTestId("explorer-output")).toContainText("alpha");
  await page.getByTestId("fields-menu").click();
  await page.locator('[data-testid="field-toggle"][data-col="name"]').click();
  await page.getByTestId("orderby-menu").click();
  await page.locator('[data-testid="orderby-add"][data-col="id"]').click();
  await page.locator('[data-testid="orderby-chip"][data-col="id"]').getByTestId("orderby-dir").click();
  await page.getByTestId("explorer-where").fill("id < 3");
  await page.getByTestId("explorer-where").press("Enter");
  await expect
    .poll(() => Object.fromEntries(new URL(page.url()).searchParams))
    .toEqual({ table: "items", field: "id", order: "id:desc", where: "id < 3", connection: "duckdb" });
  const link = page.url();
  const rows = page.getByTestId("explorer-output").locator("tbody tr");
  await page.reload();
  await expect(rows).toHaveCount(2); // this tab ran the condition

  // A new tab while this one holds its session is a new session.
  const second = await context.newPage();
  try {
    await second.goto(link, { waitUntil: "networkidle" });
    expect(await sessionId(second)).not.toBe(await sessionId(page));
    await expect(second.getByTestId("connection-status")).toContainText("duckdb");
    await expect(second.getByTestId("fields-count")).toHaveText("1/2");
    await expect(second.getByTestId("explorer-output").locator("tbody tr").first()).toContainText("3"); // not filtered yet
    await expect(second.getByTestId("explorer-where-waits")).toBeVisible();
    await expect(second.getByTestId("explorer-where")).toHaveValue("id < 3");
    await expect(second).toHaveURL(link);
    await second.getByTestId("explorer-where").press("Enter");
    await expect(second.getByTestId("explorer-output").locator("tbody tr")).toHaveCount(2);
    await expect(second.getByTestId("explorer-where-waits")).toHaveCount(0);
  } finally {
    await second.close();
  }
});

// req: session, link, url
// req: session, link, open
// req: session, link, bare
test("a link's database is selected and its page kept; a bare link lands on the Explorer", async ({ page, context, seeds }) => {
  await connect(page, CH, await seeds.testDb());
  await page.getByTestId("nav-scripts").click();
  await expect(page).toHaveURL(new RegExp(`/scripts\\?connection=clickhouse&db=${chDb()}$`));

  // A bare `/?connection=` link lands on the Explorer, not the session's page.
  await page.goto("/?connection=clickhouse&db=system", { waitUntil: "networkidle" });
  await expect(page).toHaveURL(/\/explorer\?connection=clickhouse&db=system$/);
  await page.getByTestId("nav-scripts").click();

  const second = await context.newPage();
  try {
    await second.goto("/scripts?connection=clickhouse&db=system", { waitUntil: "networkidle" });
    await expect(second.getByTestId("connection-status")).toContainText("· system");
    await expect(second).toHaveURL(/\/scripts\?connection=clickhouse&db=system$/);
  } finally {
    await second.close();
  }
});

// req: session, link, no db
test("a connection with a Database set carries no db in its links", async ({ page, seeds, baseURL }) => {
  await seeds.testDb();
  await openConnect(page);
  await startNewConnection(page, "clickhouse");
  const name = `pinned-${uid(6)}`;
  await page.getByTestId("ch-name").fill(name);
  await page.getByTestId("ch-database").fill(chDb());
  await page.getByTestId("ch-connect").click();
  await expect(page.getByTestId("connection-status")).toContainText(`${name} · ${chDb()}`);
  await page.getByTestId("nav-scripts").click();
  await expect(page).toHaveURL(new RegExp(`/scripts\\?connection=${name}$`));
  await api(`${baseURL}/api/db/connections`, { method: "DELETE", json: { name }, ok: false });
});

// req: session, link, failed
// req: session, link, failed database
test("a link that fails to open says so", async ({ page, seeds }) => {
  await connect(page, CH, await seeds.testDb());

  // The connection opens; its database does not.
  await page.goto("/scripts?connection=clickhouse&db=no_such_db", { waitUntil: "networkidle" });
  await expect(page.getByTestId("agent-toast")).toContainText("could not open database “no_such_db”");
  await expect(page.getByTestId("connection-status")).toContainText(`· ${chDb()}`);

  await page.goto("/explorer?connection=no_such_connection", { waitUntil: "networkidle" });
  await expect(page.getByTestId("agent-toast")).toContainText("no_such_connection");
  await expect(page).toHaveURL(/\/connect$/);
});

// req: session, refresh, new tab
test("a new tab opens on the last named session", async ({ browser, baseURL, leftBehind }) => {
  // A context of its own: the shared one seeds every page with a fresh session.
  await api(`${baseURL}/api/sessions/${leftBehind}`, { method: "PATCH", json: { label: "left behind" } });
  const context = await browser.newContext({ baseURL });
  try {
    const page = await context.newPage();
    await page.goto("/", { waitUntil: "networkidle" });
    await expect(page.getByTestId("session-switcher")).toContainText("left behind");
    expect(await sessionId(page)).toBe(leftBehind);
  } finally {
    await context.close();
  }
});

// req: session, switch, listed
// req: session, switch, held
// req: session, switch, pick
// req: session, switch, delete
test("the dropdown switches to a free session and deletes one, never a held one", async ({ leftBehind, page, seeds, baseURL }) => {
  const seed = await seeds.duckdb();
  await connect(page, DUCK, seed);
  const mine = await sessionId(page);
  const attach = async (tab: string) =>
    (await api(`${baseURL}/api/sessions/select`, { json: { tab } })).body.session.id as string;
  const other = `e2e-${crypto.randomUUID()}`;
  const held = await attach(other);
  const free = await attach(`${other}-free`);
  await api(`${baseURL}/api/sessions/${free}`, { method: "PATCH", json: { label: `free ${free.slice(0, 6)}` } });
  await api(`${baseURL}/api/sessions/release`, { json: { tab: `${other}-free` } });
  const row = (sid: string) => page.getByTestId(`session-row-${sid}`);
  try {
    await page.getByTestId("session-switcher").click();
    await expect(row(mine)).toContainText("this tab");
    await expect(row(mine)).toContainText("duckdb");
    await expect(row(held)).toBeDisabled();
    await expect(page.getByTestId(`session-delete-${held}`)).toHaveCount(0);
    await expect(page.getByTestId(`session-delete-${mine}`)).toHaveCount(0);
    // Most recently active first.
    const order = await page.locator('[data-testid^="session-row-"]').evaluateAll((els) => els.map((e) => e.dataset.testid));
    const at = (sid: string) => order.indexOf(`session-row-${sid}`);
    expect(at(leftBehind)).toBeGreaterThan(at(held));

    await page.getByTestId(`session-delete-${leftBehind}`).click();
    await expect(row(leftBehind)).toHaveCount(0);

    await row(free).click();
    await expect(page.getByTestId("session-switcher")).toContainText(`free ${free.slice(0, 6)}`);
    expect(await sessionId(page)).toBe(free);
    await expect(page.getByTestId("connection-status")).toHaveCount(0);
  } finally {
    await api(`${baseURL}/api/sessions/release`, { json: { tab: other }, ok: false });
  }
});

// req: session, claim, new session
test("a tab whose session is taken can move to a new one", async ({ duckPage: page, baseURL }) => {
  const sid = await sessionId(page);
  const other = `e2e-thief-${crypto.randomUUID()}`;
  await api(`${baseURL}/api/sessions/select`, { json: { tab: other, id: sid, force: true } });
  try {
    await page.getByTestId("session-taken-new").click();
    await expect(page.getByTestId("session-taken")).toHaveCount(0);
    await expect(page.getByTestId("connect-page")).toBeVisible();
    expect(await sessionId(page)).not.toBe(sid);
  } finally {
    await api(`${baseURL}/api/sessions/release`, { json: { tab: other }, ok: false });
  }
});
