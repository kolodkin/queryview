// Dashboard widgets: the <qv-*> tags an agent drops into dashboard HTML. Once
// on DuckDB (no service); drivers.spec.ts runs the widget's query path per driver.
import type { Page } from "@playwright/test";

import {
  api,
  armRemote,
  closeQueries,
  dashboardFrame,
  executeSql,
  expect,
  holdRoute,
  mcpCall,
  openDashboard,
  openNewQuery,
  queryPopupFrame,
  sessionId,
  test,
  uid,
} from "./fixtures";

// req: dashboard, loading, mark
// req: dashboard, loading, dims
// req: dashboard, loading, keep
// req: dashboard, loading, own style
test("the frame marks itself while a re-run is in flight", async ({ duckPage: page, baseURL }) => {
  const frame = await openDashboard(page, baseURL, {
    name: "loading-mark",
    html:
      "<style>@layer page{#own{opacity:.6}}</style>" +
      '<div id="controls"><span id="hint">pick one</span><div><label id="cap">Pick <qv-param name="pick"></qv-param></label>' +
      '<p><button>go</button><i id="deep">x</i></p></div></div>' +
      '<div id="results"><b id="v" data-qv-query="q" data-qv-column="name"></b></div>' +
      '<section id="kept" data-qv-keep><p id="legend">legend</p><button>csv</button></section><p id="own">restyled</p>',
    queries: { q: "SELECT name FROM items WHERE name = {pick}" },
    params: [{ name: "pick", options_query: "SELECT name FROM items ORDER BY id" }],
  });
  await expect(frame.locator("#v")).toHaveText("alpha");
  await expect(frame.locator("html")).not.toHaveAttribute("data-qv-loading");

  const release = await holdRoute(page, "**/api/runqueries");
  await frame.getByTestId("qv-param").selectOption("beta");
  await expect(frame.locator("html")).toHaveAttribute("data-qv-loading", "");
  await expect(frame.locator("#v")).toHaveText("alpha"); // the old value, marked stale
  // The bar is drawn.
  const bar = await frame.locator("html").evaluate((el) => {
    const track = getComputedStyle(el, "::before");
    return [track.height, getComputedStyle(el, "::after").animationName].join(" ");
  });
  expect(bar).toBe("4px qv-loading");
  // What holds no control dims, once (not again inside a dimmed block) and
  // three levels deep at most; a control's label, the blocks wrapping it and a
  // kept block with all it holds stay lit; the dashboard's own rule wins.
  const opacity = () =>
    frame.locator("html").evaluate(() =>
      ["#results", "#v", "#hint", "#deep", "#cap", "#controls", "#kept", "#legend", "#own"]
        .map((sel) => getComputedStyle(document.querySelector(sel)!).opacity)
        .join(" "),
    );
  await expect.poll(opacity).toBe("0.5 1 0.5 1 1 1 1 1 0.6"); // it fades in

  release();
  await expect(frame.locator("#v")).toHaveText("beta");
  await expect(frame.locator("html")).not.toHaveAttribute("data-qv-loading");
});

// req: dashboard, params, typed
// req: dashboard, params, text
test("a text param takes what is typed, as a literal", async ({ duckPage: page, baseURL }) => {
  const frame = await openDashboard(page, baseURL, {
    name: "typed",
    html: '<qv-param name="pick"></qv-param><b id="v" data-qv-query="q" data-qv-column="name"></b>',
    queries: { q: "SELECT name FROM items WHERE name = {pick}" },
    params: [{ name: "pick", kind: "text", default: "alpha" }],
  });
  await expect(frame.locator("#v")).toHaveText("alpha");
  const input = frame.getByTestId("qv-param");
  await expect(input).toHaveValue("alpha");
  await input.fill("beta");
  await input.press("Enter");
  await expect(frame.locator("#v")).toHaveText("beta");
  await input.fill("x' OR '1'='1"); // stays one string: no row is named that
  await input.press("Enter");
  await expect(frame.locator("#v")).toHaveText("—");
});

// req: dashboard, params, lines
test("a text param takes several lines, by its value or with multiline", async ({ duckPage: page, baseURL }) => {
  const frame = await openDashboard(page, baseURL, {
    name: `lines ${uid()}`,
    html:
      '<qv-param name="list"></qv-param><qv-param name="word" multiline></qv-param>' +
      '<b id="v" data-qv-query="q" data-qv-column="n"></b>',
    queries: { q: "SELECT length({list}) || '-' || length({word}) AS n" },
    params: [
      { name: "list", kind: "text", default: "a\nb" },
      { name: "word", kind: "text", default: "a" },
    ],
  });
  await expect(frame.locator("#v")).toHaveText("3-1");
  const list = frame.getByTestId("qv-param").first();
  await list.fill("a\nb\nc");
  await list.blur();
  await expect(frame.locator("#v")).toHaveText("5-1");
  await expect(list).toHaveValue("a\nb\nc");
  const word = frame.getByTestId("qv-param").last();
  await word.press("End");
  await word.press("Enter"); // a line, not a send
  await word.pressSequentially("b");
  await word.blur();
  await expect(frame.locator("#v")).toHaveText("5-3");
  await expect(word).toHaveValue("a\nb");
});

// req: dashboard, workspace value, shared
// req: dashboard, workspace value, default
// req: dashboard, workspace value, behind
test("a workspace param is typed once and shared by the workspace's dashboards", async ({ duckPage: page, baseURL }) => {
  const shared = `workspace.w_${uid()}`; // the value outlives the test: a name of its own
  const dash = (name: string) => ({
    name,
    html:
      `<qv-param name="${shared}"></qv-param><qv-param name="note"></qv-param>` +
      '<b id="v" data-qv-query="q" data-qv-column="v"></b>',
    queries: { q: `SELECT {${shared}} AS v` },
    params: [
      { name: shared, kind: "text", default: "seeded" },
      { name: "note", kind: "text" },
    ],
  });
  await api(`${baseURL}/api/dashboards`, { json: dash("shared two") });
  const frame = await openDashboard(page, baseURL, dash("shared one"));
  const box = frame.getByTestId("qv-param").first();
  await expect(frame.locator("#v")).toHaveText("seeded"); // nothing typed yet: the default
  await box.fill("typed");
  await box.press("Enter");
  await expect(frame.locator("#v")).toHaveText("typed");

  // Another dashboard of the workspace opens on what was typed.
  await page.getByTestId("dashboard-select").selectOption("shared two");
  await expect(box).toHaveValue("typed");
  await expect(frame.locator("#v")).toHaveText("typed");

  // Someone else's edit lands while this page is open: its next re-run, of
  // another selector, shows the newer value instead of writing "typed" back.
  await api(`${baseURL}/api/runqueries`, {
    headers: { "X-QV-Session": await sessionId(page) },
    json: { queries: {}, params: dash("").params, values: { [shared]: "newer" } },
  });
  const note = frame.getByTestId("qv-param").nth(1);
  await note.fill("anything");
  await note.press("Enter");
  await expect(frame.locator("#v")).toHaveText("newer");
  await expect(box).toHaveValue("newer");
});

// req: dashboard, workspace value, push
// req: dashboard, workspace value, read only
test("a pushed workspace value shows in a read-only box", async ({ duckPage: page, baseURL }) => {
  const key = `p_${uid()}`; // the value outlives the test: a name of its own
  await api(`${baseURL}/api/workspaces/default/values/${key}`, { method: "PUT", json: { value: "pushed" } });
  const frame = await openDashboard(page, baseURL, {
    name: `pushed ${key}`,
    html: `<qv-param name="workspace.${key}"></qv-param><b id="v" data-qv-query="q" data-qv-column="v"></b>`,
    queries: { q: `SELECT {workspace.${key}} AS v` },
    params: [{ name: `workspace.${key}`, kind: "text", default: "seeded", readonly: true }],
  });
  await expect(frame.locator("#v")).toHaveText("pushed");
  const box = frame.getByTestId("qv-param");
  await expect(box).toHaveValue("pushed");
  await expect(box).not.toBeEditable();
});

// req: dashboard, params, typed
test("typed text survives another selector changed before its re-run answers", async ({ duckPage: page, baseURL }) => {
  const frame = await openDashboard(page, baseURL, {
    name: "typed-then-picked",
    html:
      '<qv-param name="note"></qv-param><qv-param name="pick"></qv-param>' +
      '<b id="note" data-qv-query="q" data-qv-column="note"></b><b id="pick" data-qv-query="q" data-qv-column="pick"></b>',
    queries: { q: "SELECT {note} AS note, {pick} AS pick" },
    params: [
      { name: "note", kind: "text", default: "alpha" },
      { name: "pick", options_query: "SELECT name FROM items ORDER BY id" },
    ],
  });
  await expect(frame.locator("#pick")).toHaveText("alpha");
  await frame.locator("input").fill("typed");
  // One task: the focus blurs the text (its re-run starts), then the pick changes.
  await frame.locator("select").evaluate((el: HTMLSelectElement) => {
    el.focus();
    el.value = "beta";
    el.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await expect(frame.locator("#pick")).toHaveText("beta");
  await expect(frame.locator("#note")).toHaveText("typed");
  await expect(frame.locator("input")).toHaveValue("typed");
});

// req: dashboard, params, selector
test("qv-param reruns the dashboard", async ({ duckPage: page, baseURL }) => {
  const frame = await openDashboard(page, baseURL, {
    name: "param-widget",
    html:
      '<qv-param name="pick"></qv-param><div id="out"></div><script>' +
      "const show = () => { document.getElementById('out').textContent = window.queries.q.name.join(','); };" +
      "show(); window.onQueryResults = show;</script>",
    queries: { q: "SELECT name FROM items WHERE name = {pick}" },
    params: [{ name: "pick", options_query: "SELECT name FROM items ORDER BY id" }],
  });
  await expect(frame.locator("#out")).toHaveText("alpha");
  await frame.getByTestId("qv-param").selectOption("beta");
  await expect(frame.locator("#out")).toHaveText("beta");
});

// req: dashboard, bound values, column
// req: dashboard, bound values, follows
// req: dashboard, bound values, none
// req: dashboard, bound values, unknown column
test("data-qv-query binds an element to a value and follows a param", async ({ duckPage: page, baseURL, shot }) => {
  const frame = await openDashboard(page, baseURL, {
    name: "bound-values",
    html:
      '<qv-param name="pick"></qv-param> Item <b id="v" data-qv-query="q" data-qv-column="name"></b>' +
      ' <i id="first" data-qv-query="q"></i> <i id="bad" data-qv-query="q" data-qv-column="cost"></i>' +
      ' <i id="none" data-qv-query="empty"></i> <i id="missing" data-qv-query="toString"></i>',
    queries: {
      q: "SELECT id, name FROM items WHERE name = {pick}",
      empty: "SELECT id FROM items WHERE false",
    },
    params: [
      { name: "pick", options_query: "SELECT name FROM items ORDER BY id" },
    ],
  });
  await expect(frame.locator("#v")).toHaveText("alpha");
  await expect(frame.locator("#first")).toHaveText("1");
  await expect(frame.locator("#bad")).toHaveText("Unknown column “cost”");
  await expect(frame.locator("#none")).toHaveText("—");
  await expect(frame.locator("#missing")).toHaveText("—");
  await frame.getByTestId("qv-param").selectOption("beta");
  await expect(frame.locator("#v")).toHaveText("beta");
  await shot("bound value after a param change");
});

const VIEW = '<qv-select-view query="q" limit="2" order-by="id"></qv-select-view>';
const ITEMS = { q: "SELECT id, name FROM items" };

// req: dashboard, widget, opens
// req: dashboard, widget, pages
test("qv-select-view pages a query", async ({ duckPage: page, baseURL }) => {
  const frame = await openDashboard(page, baseURL, { name: "paging", html: VIEW, queries: ITEMS });
  const rows = frame.getByTestId("qv-results").locator("tbody tr");
  await expect(rows).toHaveCount(2);
  await expect(rows.first()).toContainText("alpha");
  await expect(frame.getByTestId("qv-prev")).toBeDisabled();
  await frame.getByTestId("qv-next").click();
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText("gamma");
  await frame.getByTestId("qv-prev").click();
  await expect(rows.first()).toContainText("alpha");
});

// req: dashboard, widget, cell template
test("a cell template designs a column", async ({ duckPage: page, baseURL, shot }) => {
  const frame = await openDashboard(page, baseURL, {
    name: "templated",
    html:
      '<qv-select-view query="q" order-by="id">' +
      '<template column="name"><a href="https://example.internal/i/{row.id}" target="_blank">{cell}</a></template>' +
      "</qv-select-view>",
    queries: ITEMS,
  });
  const link = frame.getByTestId("cell-name").first().locator("a");
  await expect(link).toHaveText("alpha");
  await expect(link).toHaveAttribute("href", "https://example.internal/i/1");
  await shot("select view with a cell template");
});

// req: dashboard, coverage, cell
// req: dashboard, coverage, follows
// req: dashboard, coverage, no total
// req: dashboard, coverage, color
// req: dashboard, coverage, label
test("qv-coverage draws the same cell in a column and bound to a query", async ({
  duckPage: page,
  baseURL,
  shot,
}) => {
  const frame = await openDashboard(page, baseURL, {
    name: "coverage",
    html:
      '<qv-param name="pick"></qv-param>' +
      '<qv-select-view query="rows"><template column="filled">' +
      '<qv-coverage value="{cell}" total="{row.total}"></qv-coverage></template></qv-select-view>' +
      '<qv-coverage id="bound" query="totals" value-column="filled" total-column="total" color="tomato"></qv-coverage>' +
      '<qv-coverage id="none" value="3" total="0" empty-text="nothing yet"></qv-coverage>',
    queries: {
      rows: "SELECT 311::BIGINT AS filled, 382::BIGINT AS total",
      totals:
        "SELECT (CASE WHEN {pick} = 'alpha' THEN 311 ELSE 382 END)::BIGINT AS filled, 382::BIGINT AS total",
    },
    params: [{ name: "pick", options_query: "SELECT name FROM items ORDER BY id" }],
  });
  const inCell = frame.getByTestId("cell-filled").getByTestId("qv-coverage");
  const bound = frame.locator("#bound").getByTestId("qv-coverage");
  const barWidth = (cell: typeof bound) =>
    cell.getByTestId("qv-coverage-bar").evaluate((el) => el.getBoundingClientRect().width);
  for (const cell of [inCell, bound]) {
    await expect(cell).toHaveAttribute("aria-label", "311 of 382 (81.4%), 71 missing");
    await expect(cell).toHaveAttribute("title", "311 of 382 (81.4%), 71 missing");
    await expect(cell).toHaveText("81.4%311 of 382");
    expect(await barWidth(cell)).toBeCloseTo((128 * 311) / 382, 0);
  }
  const bar = (cell: typeof bound) => cell.getByTestId("qv-coverage-bar");
  await expect(bar(inCell)).toHaveCSS("background-color", "rgb(129, 140, 248)");
  await expect(bar(bound)).toHaveCSS("background-color", "rgb(255, 99, 71)");
  const none = frame.locator("#none").getByTestId("qv-coverage");
  await expect(none).toHaveText("nothing yet");
  await expect(none.getByTestId("qv-coverage-bar")).toHaveCount(0);
  await shot("coverage in a column and bound");

  await frame.getByTestId("qv-param").selectOption("beta");
  await expect(bound).toHaveAttribute("aria-label", "382 of 382 (100.0%), 0 missing");
});

// req: dashboard, widget, own error
test("a widget query error stays in the widget", async ({ duckPage: page, baseURL }) => {
  const frame = await openDashboard(page, baseURL, {
    name: "typo",
    html: VIEW,
    queries: { q: "SELECT * FROM no_such_table" },
  });
  await expect(frame.getByTestId("qv-error")).toContainText("no_such_table");
  await expect(page.getByTestId("dashboard-error")).toHaveCount(0);
});

// req: dashboard, widget, unknown query
// `constructor` is on every object: a lookup must not find it.
for (const query of ["missing", "constructor"]) {
  test(`an unknown query name runs nothing [${query}]`, async ({ duckPage: page, baseURL }) => {
    const frame = await openDashboard(page, baseURL, {
      name: `unknown-${query}`,
      html: `<qv-select-view query="${query}"></qv-select-view>`,
      queries: ITEMS,
    });
    await expect(frame.getByTestId("qv-error")).toHaveText(`Unknown query “${query}”`);
  });
}

// req: dashboard, widget, fields
test("the fields picker stays open on an inside click", async ({ duckPage: page, baseURL }) => {
  const frame = await openDashboard(page, baseURL, { name: "fields", html: VIEW, queries: ITEMS });
  await expect(frame.getByTestId("qv-results").locator("th")).toHaveCount(2);
  await frame.getByTestId("qv-fields").click();
  await frame.getByTestId("fields-menu").click();
  const toggle = frame.locator('[data-testid="field-toggle"][data-col="id"]');
  await toggle.click();
  await expect(toggle).toBeVisible();
  await expect(frame.getByTestId("qv-results").locator("th")).toHaveCount(1);
});

// req: dashboard, widget, owns query
test("a widget query is not in window.queries", async ({ duckPage: page, baseURL }) => {
  const frame = await openDashboard(page, baseURL, {
    name: "owned",
    html:
      VIEW +
      '<div id="keys"></div><script>' +
      "document.getElementById('keys').textContent = Object.keys(window.queries).join(',');</script>",
    queries: { ...ITEMS, other: "SELECT 1 AS one" },
  });
  await expect(frame.locator("#keys")).toHaveText("other");
  await expect(frame.getByTestId("qv-results").locator("tbody tr")).toHaveCount(2);
});

// req: dashboard, new query, draft
// req: dashboard, new query, save
test("New query runs ad-hoc SQL and saves as a dashboard", async ({ duckPage: page, shot }) => {
  const frame = await openNewQuery(page);
  await expect(frame.getByTestId("qv-error")).toHaveText("Enter a query.");

  await executeSql(page, "SELECT name FROM items ORDER BY id");
  const rows = frame.getByTestId("qv-results").locator("tbody tr");
  await expect(rows).toHaveCount(3);
  await shot("new query draft");

  // Saving a draft asks for its name; the saved dashboard carries the SQL.
  page.once("dialog", (d) => d.accept("scratch"));
  await page.getByTestId("dashboard-save").click();
  await expect(page.getByTestId("dashboard-select")).toHaveValue("scratch");
  await page.reload();
  await expect(rows).toHaveCount(3);
});

// req: dashboard, sql panel, query
// req: dashboard, sql panel, execute
// req: dashboard, sql panel, state
test("Execute keeps the page state", async ({ duckPage: page, baseURL, shot }) => {
  const frame = await openDashboard(page, baseURL, {
    name: "stateful",
    html: '<input id="keep">' + VIEW,
    queries: ITEMS,
  });
  const rows = frame.getByTestId("qv-results").locator("tbody tr");
  await expect(rows).toHaveCount(2);
  await frame.locator("#keep").fill("x");

  await page.getByTestId("dashboard-edit-queries").click();
  await expect(page.getByTestId("dash-sql")).toHaveValue(ITEMS.q);
  // The popup shows the picked query's rows in a table of its own.
  const popupRows = queryPopupFrame(page).getByTestId("qv-results").locator("tbody tr");
  await expect(popupRows).toHaveCount(3);
  await shot("edit queries popup");
  await page.getByTestId("dash-sql").fill("SELECT id, name FROM items WHERE id = 3");
  await page.getByTestId("dash-sql-execute").click();
  await expect(popupRows).toHaveCount(1);
  await shot("edit queries popup after execute");
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText("gamma");
  await expect(frame.locator("#keep")).toHaveValue("x");
});

// req: dashboard, new query, remembered
test("an edited agent draft keeps its params over a reload", async ({ duckPage: page, baseURL }) => {
  const sid = await armRemote(page);
  const out = await mcpCall(baseURL!, "push_dashboard", {
    session_id: sid,
    html: '<b id="v" data-qv-query="q" data-qv-column="v"></b>',
    queries: { q: "SELECT {pick} AS v" },
    params: [{ name: "pick", kind: "text", default: "alpha" }],
  });
  expect(out).toMatchObject({ pushed: true });
  const v = dashboardFrame(page).locator("#v");
  await expect(v).toHaveText("alpha");
  await page.getByTestId("dashboard-edit-queries").click();
  await page.getByTestId("dash-sql").fill("SELECT upper({pick}) AS v");
  await page.getByTestId("dash-sql-execute").click();
  await closeQueries(page);
  await expect(v).toHaveText("ALPHA");
  await page.reload();
  await expect(v).toHaveText("ALPHA");
});

// req: query, edit lock
// req: query, edit lock released
test("an agent push is blocked while the SQL panel has focus", async ({ duckPage: page, baseURL }) => {
  const sid = await armRemote(page);
  await openDashboard(page, baseURL, { name: "locked", html: VIEW, queries: ITEMS });
  await page.getByTestId("dashboard-edit-queries").click();
  await Promise.all([
    page.waitForResponse((r) => r.url().endsWith("/api/remote/lock")), // focus takes the lock
    page.getByTestId("dash-sql").click(),
  ]);
  const push = () => mcpCall(baseURL!, "push_dashboard", { session_id: sid, html: "<p>agent</p>", queries: { q: "SELECT 1" } });
  expect(await push()).toMatchObject({ pushed: false, message: "blocked, user editing" });
  await expect(page.getByTestId("dash-sql")).toHaveValue(ITEMS.q);
  await Promise.all([
    page.waitForResponse((r) => r.url().endsWith("/api/remote/lock") && r.request().postDataJSON().action === "release"),
    page.getByTestId("dash-sql").blur(),
  ]);
  expect((await push()).pushed).toBe(true);
});

// req: dashboard, sql panel, failed
test("Execute reports a failing chart query", async ({ duckPage: page, baseURL }) => {
  const frame = await openDashboard(page, baseURL, {
    name: "chart",
    html: '<div id="out"></div><script>document.getElementById("out").textContent = window.queries.q.name[0];</script>',
    queries: { q: "SELECT name FROM items ORDER BY id" },
  });
  await expect(frame.locator("#out")).toHaveText("alpha");
  await page.getByTestId("dashboard-edit-queries").click();
  await page.getByTestId("dash-sql").fill("SELECT * FROM no_such_table");
  await page.getByTestId("dash-sql-execute").click();
  await expect(page.getByTestId("dashboard-error")).toContainText("no_such_table");
  await expect(frame.locator("#out")).toHaveText("alpha"); // the page stays up
});

// req: dashboard, widget, pages
test("limit and offset apply on Enter", async ({ duckPage: page, baseURL }) => {
  const frame = await openDashboard(page, baseURL, { name: "limits", html: VIEW, queries: ITEMS });
  const rows = frame.getByTestId("qv-results").locator("tbody tr");
  await expect(rows).toHaveCount(2);
  const limit = frame.getByTestId("qv-limit");
  await limit.fill(""); // clearing must not snap to 1 and prefix what is typed next
  await limit.pressSequentially("1.5");
  await limit.press("Enter");
  await expect(rows).toHaveCount(1);
  await expect(limit).toHaveValue("1");
});

// req: dashboard, widget, newest
test("a slow page does not overwrite a later one", async ({ duckPage: page, baseURL }) => {
  const frame = await openDashboard(page, baseURL, { name: "slow", html: VIEW, queries: ITEMS });
  const rows = frame.getByTestId("qv-results").locator("tbody tr");
  await expect(rows.first()).toContainText("alpha");
  // Hold back the offset-2 page until after the offset-0 page has landed.
  let release!: () => void;
  const held = new Promise<void>((r) => (release = r));
  await page.route("**/api/db/query", async (route) => {
    if (route.request().postDataJSON().offset === 2) await held;
    await route.continue();
  });
  const answered = (n: number) =>
    page.waitForResponse((r) => r.url().endsWith("/api/db/query") && r.request().postDataJSON().offset === n);
  const [early, late] = [answered(0), answered(2)];
  const offset = frame.getByTestId("qv-offset");
  await offset.fill("2");
  await offset.press("Enter");
  await offset.fill("0");
  await offset.press("Enter");
  await early;
  release();
  await (await late).finished();
  await page.waitForTimeout(300); // for the frame to draw it, were it to
  await expect(rows.first()).toContainText("alpha");
  await expect(rows).toHaveCount(2);
});

// req: dashboard, sql panel, until executed
test("a widget pages the executed SQL, not a half-typed edit", async ({ duckPage: page, baseURL }) => {
  const frame = await openDashboard(page, baseURL, { name: "draft-sql", html: VIEW, queries: ITEMS });
  const rows = frame.getByTestId("qv-results").locator("tbody tr");
  await expect(rows).toHaveCount(2);
  await page.getByTestId("dashboard-edit-queries").click();
  await page.getByTestId("dash-sql").fill("SELECT id, name FROM items WHERE id = 1"); // not executed
  await closeQueries(page);
  await frame.getByTestId("qv-next").click();
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText("gamma");
});

// req: dashboard, save, saved
test("a saved edit is what reopens, not the draft it was saved from", async ({ duckPage: page }) => {
  const frame = await openNewQuery(page);
  await executeSql(page, "SELECT name FROM items WHERE id = 1");
  page.once("dialog", (d) => d.accept("first"));
  await page.getByTestId("dashboard-save").click();
  await expect(page.getByTestId("dashboard-select")).toHaveValue("first");
  await expect(page.getByTestId("dashboard-save")).toBeDisabled(); // nothing unsaved

  await executeSql(page, "SELECT name FROM items WHERE id = 2");
  await expect(frame.getByTestId("qv-results")).toContainText("beta");
  await expect(page.getByTestId("dashboard-save")).toBeEnabled();
  const saved = page.waitForResponse((r) => r.url().endsWith("/api/dashboards") && r.request().method() === "POST");
  await page.getByTestId("dashboard-save").click();
  await saved;
  await expect(page.getByTestId("dashboard-save")).toHaveText("Saved");

  await page.getByTestId("dashboard-select").selectOption(""); // leave, then come back
  await page.getByTestId("dashboard-select").selectOption("first");
  await expect(frame.getByTestId("qv-results")).toContainText("beta");
});

// req: dashboard, save, edits
test("saving a draft does not run a half-typed edit", async ({ duckPage: page }) => {
  const frame = await openNewQuery(page);
  await executeSql(page, "SELECT name FROM items WHERE id = 1");
  await expect(frame.getByTestId("qv-results")).toContainText("alpha");
  await page.getByTestId("dashboard-edit-queries").click();
  await page.getByTestId("dash-sql").fill("SELECT name FROM items WHERE id = 3"); // not executed
  await closeQueries(page);
  page.once("dialog", (d) => d.accept("half"));
  await page.getByTestId("dashboard-save").click();
  await expect(page.getByTestId("dashboard-select")).toHaveValue("half");
  await expect(frame.getByTestId("qv-results")).toContainText("alpha");
  await page.getByTestId("dashboard-edit-queries").click();
  await expect(page.getByTestId("dash-sql")).toHaveValue("SELECT name FROM items WHERE id = 3");
});

// req: dashboard, new query, back
test("Back from a draft opened by link leaves the dashboard page", async ({ duckPage: page }) => {
  await page.getByTestId("nav-scripts").click();
  await expect(page.getByTestId("scripts-input")).toBeVisible();
  await page.goto("/dashboard?new");
  await expect(page.getByTestId("dash-sql")).toBeVisible();
  await page.goBack();
  await expect(page.getByTestId("scripts-input")).toBeVisible();
});

// req: dashboard, widget, opens
// req: dashboard, widget, fields
test("Fields keeps the columns already picked", async ({ duckPage: page, baseURL }) => {
  const frame = await openDashboard(page, baseURL, {
    name: "picked",
    html: '<qv-select-view query="q" fields="name"></qv-select-view>',
    queries: { q: "SELECT id, name FROM items" },
  });
  const heads = frame.getByTestId("qv-results").locator("th");
  await expect(heads).toHaveCount(1);
  await frame.getByTestId("qv-fields").click();
  await expect(frame.getByTestId("fields-count")).toHaveText("1/2");
  await expect(heads).toHaveCount(1);
});

// req: dashboard, widget, csv failed
test("a failed CSV download says why", async ({ duckPage: page, baseURL }) => {
  const frame = await openDashboard(page, baseURL, {
    name: "csv-fail",
    html: '<qv-select-view query="q"></qv-select-view>',
    queries: { q: "SELECT * FROM no_such_table" },
  });
  await expect(frame.getByTestId("qv-error")).toBeVisible();
  await frame.getByTestId("qv-csv").click();
  await expect(page.getByTestId("dashboard-error")).toContainText("no_such_table");
});

// req: dashboard, new query, remembered
test("a New query draft survives leaving the page and a reload", async ({ duckPage: page }) => {
  const frame = await openNewQuery(page);
  await executeSql(page, "SELECT name FROM items WHERE id = 2");
  await expect(frame.getByTestId("qv-results")).toContainText("beta");

  await page.getByTestId("nav-explorer").click();
  await page.getByTestId("nav-dashboard").click();
  await page.getByTestId("dashboard-edit-queries").click();
  await expect(page.getByTestId("dash-sql")).toHaveValue("SELECT name FROM items WHERE id = 2");
  await expect(frame.getByTestId("qv-results")).toContainText("beta");

  await page.reload();
  await page.getByTestId("dashboard-edit-queries").click();
  await expect(page.getByTestId("dash-sql")).toHaveValue("SELECT name FROM items WHERE id = 2");
  await expect(frame.getByTestId("qv-results")).toContainText("beta");
});

// req: dashboard, sql panel, edited only
test("Execute re-runs only the queries that were edited", async ({ duckPage: page, baseURL }) => {
  const frame = await openDashboard(page, baseURL, {
    name: "partial",
    html:
      '<div id="chart"></div><script>' +
      "const show = (q) => { document.getElementById('chart').textContent = q.chart.name.join(','); };" +
      "show(window.queries); window.onQueryResults = show;</script>" +
      '<qv-select-view id="a" query="a"></qv-select-view><qv-select-view id="b" query="b"></qv-select-view>',
    queries: {
      chart: "SELECT name FROM items WHERE id = 1",
      a: "SELECT name FROM items WHERE id = 2",
      b: "SELECT name FROM items WHERE id = 3",
    },
  });
  await expect(frame.locator("#chart")).toHaveText("alpha");
  await expect(frame.locator("#b").getByTestId("qv-results")).toContainText("gamma");

  // The popup's own table runs the picked query too: let it settle first.
  const popup = queryPopupFrame(page).getByTestId("qv-results");
  await page.getByTestId("dashboard-edit-queries").click();
  await page.getByTestId("dash-sql-query").selectOption("a");
  await expect(popup).toContainText("beta");

  // Record what each Execute sends to the database.
  const sent: string[] = [];
  page.on("request", (r) => {
    if (r.url().endsWith("/api/db/query")) sent.push(r.postDataJSON().query);
    if (r.url().endsWith("/api/runqueries")) sent.push(...Object.keys(r.postDataJSON().queries));
  });

  const one = "SELECT name FROM items WHERE id = 1";
  await page.getByTestId("dash-sql").fill(one);
  await page.getByTestId("dash-sql-execute").click();
  await expect(frame.locator("#a").getByTestId("qv-results")).toContainText("alpha");
  await expect(popup).toContainText("alpha");
  await expect(frame.locator("#b").getByTestId("qv-results")).toContainText("gamma");
  await expect(frame.locator("#chart")).toHaveText("alpha");
  expect(sent).toEqual([one]); // one run shared by widget a and the popup's table; b and chart did not re-run

  await page.getByTestId("dash-sql-query").selectOption("chart");
  await expect(popup).toContainText("alpha");
  await expect.poll(() => sent.length).toBe(2); // the popup's table ran the picked query
  sent.length = 0;
  const two = "SELECT name FROM items WHERE id = 2";
  await page.getByTestId("dash-sql").fill(two);
  await page.getByTestId("dash-sql-execute").click();
  await expect(frame.locator("#chart")).toHaveText("beta");
  await expect(popup).toContainText("beta");
  expect(sent.sort()).toEqual([two, "chart"]); // the edited page query and the popup's table; neither widget
});

// A dashboard with one search box over `sql`, counting the searches and runs it posts.
async function openSearch(page: Page, baseURL: string | undefined, name: string, sql: string) {
  const frame = await openDashboard(page, baseURL, {
    name,
    html: '<qv-param name="record"></qv-param><b id="v" data-qv-query="q"></b>',
    queries: { q: "SELECT 'picked ' || {record} AS v" },
    params: [{ name: "record", kind: "value", search: true, options_query: sql }],
  });
  const box = frame.getByRole("combobox", { name: "record" });
  await expect(box).toBeVisible();
  const searches: string[] = [];
  const runs: string[] = [];
  page.on("request", (r) => {
    if (r.url().endsWith("/api/db/query")) searches.push(r.postDataJSON().values.search_text);
    if (r.url().endsWith("/api/runqueries")) runs.push(r.postDataJSON().values.record);
  });
  return { frame, box, options: frame.getByRole("option"), note: frame.getByTestId("qv-options-note"), v: frame.locator("#v"), searches, runs };
}

// 30 names, "Ann" twice: the value is not the label.
const PEOPLE =
  "SELECT * FROM (SELECT range + 100 AS id, CASE WHEN range < 2 THEN 'Ann' ELSE 'Bob ' || lpad(range::VARCHAR, 2, '0') END AS name FROM range(30)) " +
  "WHERE name ILIKE '%' || {search_text} || '%' ORDER BY name, id";

// req: dashboard, search, typing
// req: dashboard, search, pick
// req: dashboard, search, label
// req: dashboard, search, top
// req: dashboard, search, empty text
// req: dashboard, search, opens empty
test("a search box suggests while typing and runs the dashboard once, on a pick", async ({ duckPage: page, baseURL, shot }) => {
  const { frame, box, options, note, v, searches, runs } = await openSearch(page, baseURL, "search-pick", PEOPLE);
  await expect(box).toHaveValue("");
  await expect(v).toHaveText("—"); // its query waits

  await box.click();
  await expect(options).toHaveCount(10);
  await expect(note).toHaveText("First 10 shown. Type more to narrow.");
  await expect(options.first()).toHaveText("Ann100"); // a repeated name shows its id
  await expect(options.nth(2)).toHaveText("Bob 02");
  await shot("search opens on the first options");

  await box.pressSequentially("ann", { delay: 30 });
  await expect(options).toHaveText(["Ann100", "Ann101"]);
  await expect(note).toHaveText("");
  await shot("search narrows while typing");
  expect(searches).toEqual(["", "ann"]); // one search for the three keys
  expect(runs).toEqual([]);

  await options.nth(1).click();
  await expect(v).toHaveText("picked 101");
  await expect(box).toHaveValue("Ann");
  await shot("search picked");
  await expect(frame.getByTestId("qv-options")).toHaveCount(0); // the click did not open it again
  expect(runs).toEqual(["101"]);
  expect(searches).toEqual(["", "ann"]);
});

// req: dashboard, search, limit
test("a search box's limit sets how many matches it lists", async ({ duckPage: page, baseURL }) => {
  const frame = await openDashboard(page, baseURL, {
    name: "search-limit",
    html: ["3", "100", "0", "many"].map((n) => `<div><qv-param name="record" limit="${n}"></qv-param></div>`).join(""),
    queries: { q: "SELECT {record} AS v" },
    params: [{ name: "record", search: true, options_query: PEOPLE }],
  });
  const note = frame.getByTestId("qv-options-note");
  // Out of range or not a number: the default.
  for (const [i, count, text] of [[0, 3, "First 3 shown. Type more to narrow."], [1, 30, ""], [2, 10, "First 10 shown. Type more to narrow."], [3, 10, "First 10 shown. Type more to narrow."]] as const) {
    await frame.getByRole("combobox").nth(i).focus();
    await page.keyboard.press("ArrowDown");
    await expect(frame.getByRole("option")).toHaveCount(count);
    await expect(note).toHaveText(text);
  }
});

// req: dashboard, search, keyboard
// req: dashboard, search, dismissed
// req: dashboard, search, combobox
test("a search box works from the keyboard, as a combobox", async ({ duckPage: page, baseURL }) => {
  const { frame, box, options, v, runs } = await openSearch(page, baseURL, "search-keys", PEOPLE);
  await expect(box).toHaveAttribute("aria-expanded", "false");
  await box.focus();
  await box.press("ArrowDown");
  await expect(box).toHaveAttribute("aria-expanded", "true");
  await expect(options).toHaveCount(10);
  await box.press("ArrowDown");
  await box.press("ArrowDown");
  await box.press("ArrowUp");
  const highlighted = frame.getByRole("option", { selected: true });
  await expect(highlighted).toHaveText("Ann101");
  await expect(box).toHaveAttribute("aria-activedescendant", (await highlighted.getAttribute("id"))!);
  await expect(box).toHaveAttribute("aria-controls", (await frame.getByRole("listbox").getAttribute("id"))!);
  await box.press("Enter");
  await expect(v).toHaveText("picked 101");
  await expect(box).toHaveValue("Ann");

  // Typing over a pick starts a new search; Escape and leaving the box undo it.
  for (const leave of [() => box.press("Escape"), () => box.blur()]) {
    await box.focus();
    await box.pressSequentially("bob 07");
    await expect(options).toHaveText(["Bob 07"]);
    await leave();
    await expect(options).toHaveCount(0);
    await expect(box).toHaveValue("Ann");
  }
  expect(runs).toEqual(["101"]);
});

// req: dashboard, search, newest
test("a late answer to an older search is ignored", async ({ duckPage: page, baseURL }) => {
  const { box, options, v } = await openSearch(page, baseURL, "search-late", PEOPLE);
  let release = () => {};
  const held = new Promise<void>((r) => (release = r));
  await page.route("**/api/db/query", async (route) => {
    if (route.request().postDataJSON().values.search_text === "ann") await held;
    await route.continue();
  });
  const asked = page.waitForRequest((r) => r.url().endsWith("/api/db/query") && r.postDataJSON().values.search_text === "ann");
  await box.fill("ann");
  await asked;
  await box.fill("bob 07");
  await expect(options).toHaveText(["Bob 07"]);
  const late = page.waitForResponse((r) => r.request().postDataJSON()?.values?.search_text === "ann");
  release();
  await (await late).finished();
  // Enter picks what is listed: still the newer text's match.
  await box.press("Enter");
  await expect(v).toHaveText("picked 107");
});

// req: dashboard, search, set
// req: dashboard, search, own error
test("setParams sets a searched value, and a failed search stays in its list", async ({ duckPage: page, baseURL, shot }) => {
  const { frame, box, note, v } = await openSearch(page, baseURL, "search-set", "SELECT nope FROM items WHERE name = {search_text}");
  await frame.locator("html").evaluate(() => (window as never as { setParams(v: object): void }).setParams({ record: "zz-9" }));
  await expect(v).toHaveText("picked zz-9");
  await expect(box).toHaveValue("zz-9");
  await box.click();
  await expect(note).toContainText("nope");
  await shot("search failed");
  await expect(v).toHaveText("picked zz-9");
});

// req: dashboard, search, kept
test("a pick shows at once, outlives another selector, and is typed over", async ({ duckPage: page, baseURL }) => {
  const frame = await openDashboard(page, baseURL, {
    name: "search-kept",
    html: '<qv-param name="record"></qv-param><b id="v" data-qv-query="q"></b><div style="height:3000px"></div>',
    queries: { q: "SELECT {record} || ' in ' || {region} AS v" },
    params: [
      { name: "region", options: ["eu", "us"] },
      { name: "record", search: true, options_query: PEOPLE.replace("ORDER BY", "AND {region} = 'eu' ORDER BY") },
    ],
  });
  const box = frame.getByRole("combobox");
  const options = frame.getByRole("option");
  await expect(frame.locator("#v")).toHaveText("—");
  const release = await holdRoute(page, "**/api/runqueries");
  await box.click();
  await options.nth(1).click();
  await expect(box).toHaveValue("Ann"); // before the run answers
  release();
  await expect(frame.locator("#v")).toHaveText("101 in eu");

  // The page's own script changes only the region.
  const region = (r: string) =>
    frame.locator("html").evaluate((_, v) => (window as never as { setParams(v: object): void }).setParams({ region: v }), r);
  await region("us");
  await expect(frame.locator("#v")).toHaveText("101 in us");
  await expect(box).toHaveValue("Ann");
  await region("eu");
  await expect(frame.locator("#v")).toHaveText("101 in eu");

  // Pasted text replaces the label; a scroll keeps it and its list.
  await expect(box).toBeFocused();
  await page.keyboard.insertText("bob 07");
  await expect(options).toHaveText(["Bob 07"]);
  await frame.locator("html").evaluate(() => window.scrollBy(0, 20));
  await expect(box).toHaveValue("bob 07");
  await expect(options).toHaveText(["Bob 07"]);

  // An open list follows a param its options_query reads.
  await region("us");
  await expect(frame.getByTestId("qv-options-note")).toHaveText("No matches.");
});
