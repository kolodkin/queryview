// The explorer page beyond the per-driver browse flow in acceptance.spec.ts:
// stale runs, refresh, views, the sidebar and loaders (same seeds as
// drivers.spec.ts).
import type { Route } from "@playwright/test";
import { CASES, CH, DUCK, armRemote, chDb, chExec, connect, dbExec, expect, holdRoute, mcpCall, tableRow, test } from "./fixtures";

const PG = CASES.find((c) => c.id === "postgres")!;
const MY = CASES.find((c) => c.id === "mysql")!;
const SQ = CASES.find((c) => c.id === "sqlite")!;

// Mirrors DEFAULT_SIDEBAR_WIDTH in frontend/src/app/explorerSettings.ts.
const DEFAULT_WIDTH = 256;

/** A route handler that holds the response for `ms`, long enough for a loader
 * to be observable. */
const hold = (ms: number) => async (route: Route) => {
  await new Promise((r) => setTimeout(r, ms));
  // The page may have navigated away meanwhile; then there is nothing to continue.
  await route.continue().catch(() => {});
};

// req: explorer, rows, newest
// req: explorer, rows, reload, menu
test("explorer stale run does not overwrite the newest", async ({ duckPage: page }) => {
  // Adding an order-by column and flipping its direction fire two browse runs
  // back to back. The two are held at the network and released in reverse,
  // so the superseded ASC response always lands after the DESC one; the rows
  // shown must still be the newest run's.

  await page.getByTestId("nav-explorer").click();
  await tableRow(page, "items").click();
  const output = page.getByTestId("explorer-output");
  await expect(output).toContainText("alpha");
  await expect(page.getByTestId("fields-count")).toHaveText("2/2");
  await page.getByTestId("orderby-menu").click();

  // From here on, hold every browse run instead of letting it reach the server.
  const held: Route[] = [];
  await page.route("**/api/db/query", (route) => {
    held.push(route);
  });

  const chip = page.locator('[data-testid="orderby-chip"][data-col="id"]');
  await Promise.all([
    page.waitForRequest("**/api/db/query"),
    page.locator('[data-testid="orderby-add"][data-col="id"]').click(), // id ASC
  ]);
  // The rows are covered meanwhile, the open menu over them is not.
  await expect(page.getByTestId("explorer-busy")).toBeVisible();
  await page.locator('[data-testid="orderby-add"][data-col="name"]').click({ trial: true });
  await Promise.all([page.waitForRequest("**/api/db/query"), chip.getByTestId("orderby-dir").click()]); // id DESC
  // The request fires before its route handler runs.
  await expect.poll(() => held.length).toBe(2);
  const [asc, desc] = held;

  // The DESC run answers first and its rows land.
  await desc.continue();
  await expect(output.locator("tbody tr").first()).toContainText("gamma");

  // The ASC run it superseded answers last, and must not win. Waiting on the
  // response keeps the assertion behind the app's handling of it.
  await Promise.all([page.waitForResponse("**/api/db/query"), asc.continue()]);
  await expect(output.locator("tbody tr").first()).toContainText("gamma");
});

// req: explorer, refresh
// req: explorer, rows, reload
test("refresh reloads the rows from the database", async ({ page, seeds, shot }) => {
  // The refresh button next to the table name re-runs the browse query: a row
  // inserted since the last load appears, and the loader shows while the
  // request is in flight.
  await seeds.testDb();
  const table = `${chDb()}.fresh_rows`;
  await chExec(`CREATE TABLE ${table} (id UInt32, name String) ENGINE = MergeTree ORDER BY id`);
  try {
    await chExec(`INSERT INTO ${table} VALUES (1, 'first')`);
    await connect(page, CH, chDb());
    await page.getByTestId("nav-explorer").click();
    await tableRow(page, "fresh_rows").click();
    const output = page.getByTestId("explorer-output");
    await expect(output).toContainText("first");
    await expect(output).not.toContainText("second");

    await chExec(`INSERT INTO ${table} VALUES (2, 'second')`);
    const release = await holdRoute(page, "**/api/db/query");
    await page.getByTestId("explorer-refresh").click();
    await expect(page.getByTestId("explorer-busy")).toBeVisible();
    // The old rows stay, and the cover takes their clicks.
    await expect(output).toContainText("first");
    await expect(output.click({ trial: true, timeout: 200 })).rejects.toThrow("explorer-busy");
    await expect(page.getByTestId("explorer-busy")).toHaveCSS("opacity", "1"); // faded in
    await shot("explorer rows reloading");
    release();
    await expect(output).toContainText("second");
    await expect(page.getByTestId("explorer-busy")).toHaveCount(0);
  } finally {
    await chExec(`DROP TABLE IF EXISTS ${table}`);
  }
});

for (const c of CASES) {
  // req: explorer, where, sql
  test(`Where filters the rows in the database's SQL [${c.id}]`, async ({ page, seeds }) => {
    await connect(page, c, await seeds[c.seed]());
    await tableRow(page, "items").click();
    const rows = page.getByTestId("explorer-output").locator("tbody tr");
    await expect(rows).toHaveCount(3);
    await page.getByTestId("explorer-where").fill("name LIKE '%et%' OR id = 3");
    await page.getByTestId("explorer-where").press("Enter");
    await expect(rows).toHaveCount(2);
    await expect(rows.first()).toContainText("beta");
  });
}

// req: explorer, where, kept
// req: explorer, where, cleared
// req: explorer, where, refused
test("Where starts at the first page, lasts through paging and sorting, and clears", async ({ duckPage: page, shot }) => {
  await tableRow(page, "items").click();
  const where = page.getByTestId("explorer-where");
  const output = page.getByTestId("explorer-output");
  const rows = output.locator("tbody tr");
  await expect(rows).toHaveCount(3);
  await page.getByTestId("explorer-limit").fill("1");
  await page.getByTestId("explorer-limit").blur();
  await expect(rows).toHaveCount(1);
  await page.getByTestId("explorer-next").click();
  await expect(page.getByTestId("explorer-offset")).toHaveText("offset 1");

  await where.fill("id > 1");
  await where.press("Enter");
  await expect(page.getByTestId("explorer-offset")).toHaveText("offset 0");
  await expect(rows).toContainText(["beta"]);
  await page.getByTestId("explorer-next").click();
  await expect(rows).toContainText(["gamma"]);
  await page.getByTestId("explorer-prev").click();
  await expect(rows).toContainText(["beta"]);
  await page.getByTestId("orderby-menu").click();
  await page.locator('[data-testid="orderby-add"][data-col="id"]').click();
  await page.locator('[data-testid="orderby-chip"][data-col="id"]').getByTestId("orderby-dir").click();
  await expect(rows).toContainText(["gamma"]);
  await page.getByTestId("explorer-refresh").click();
  await expect(rows).toContainText(["gamma"]);
  await shot("explorer where");

  // A refused condition keeps the rows on screen beside the error.
  await where.fill("nope = 1");
  await where.press("Enter");
  await expect(page.getByTestId("explorer-error")).toContainText("nope");
  await expect(rows).toContainText(["gamma"]);
  await shot("explorer where error");

  // A comment is refused: pasted over lines, it would hide those after it.
  await where.fill("id > 1 -- AND id < 3");
  await where.press("Enter");
  await expect(page.getByTestId("explorer-error")).toContainText("syntax error");

  await page.getByTestId("explorer-limit").fill("100");
  await where.fill("");
  await expect(rows).toHaveCount(3);
  await expect(page.getByTestId("explorer-error")).toHaveCount(0);
  await expect(page).not.toHaveURL(/where=/);
});

// req: explorer, where, other table
test("picking another table drops the condition", async ({ page, seeds }) => {
  await connect(page, DUCK, await seeds.duckdbLongNames());
  const tables = page.getByTestId("explorer-table");
  await tables.nth(0).click();
  const where = page.getByTestId("explorer-where");
  await where.fill("1 = 0");
  await where.press("Enter");
  await expect(page).toHaveURL(/where=/);
  await tables.nth(0).click(); // the open table: nothing changes
  await expect(page).toHaveURL(/where=/);
  await tables.nth(1).click();
  await expect(where).toHaveValue("");
  await expect(page).not.toHaveURL(/where=/);
});

// req: explorer, where, shown
test("a filtered page shows its condition when the fields fail to load", async ({ duckPage: page }) => {
  await tableRow(page, "items").click();
  await page.getByTestId("explorer-where").fill("id = 2");
  await page.getByTestId("explorer-where").press("Enter");
  await expect(page).toHaveURL(/where=/);
  await page.route("**/api/db/describe", (route) => route.abort());
  await page.reload();
  await expect(page.getByTestId("explorer-output").locator("tbody tr")).toHaveCount(1);
  await expect(page.getByTestId("explorer-where")).toHaveValue("id = 2");
});

// Drivers that flag views: they follow the tables under a Views heading.
for (const c of CASES.filter((c) => ["clickhouse", "postgres", "mysql"].includes(c.id))) {
  // req: explorer, tables, views
  test(`views are listed under their own heading [${c.id}]`, async ({ page, seeds, shot }) => {
    await seeds[c.seed]();
    // ClickHouse runs over HTTP with no default database, so it qualifies names.
    const name = (n: string) => (c.id === "clickhouse" ? `${chDb()}.${n}` : n);
    const run = (sql: string) =>
      c.id === "clickhouse" ? chExec(sql) : dbExec(c.id as "postgres" | "mysql", chDb(), sql);
    // "a_" sorts before "items", so the grouping, not the name order, puts it after.
    await run(`CREATE VIEW ${name("a_items_view")} AS SELECT * FROM ${name("items")}`);
    try {
      await connect(page, c, chDb());
      await page.getByTestId("nav-explorer").click();
      const rows = page.getByTestId("explorer-table");
      await expect(rows.first()).toHaveAttribute("data-table", "items");
      await expect(rows.last()).toHaveAttribute("data-table", "a_items_view");
      await expect(page.getByTestId("explorer-views-heading")).toHaveText("Views");
      await expect(page.getByTestId("explorer-table-filter")).toHaveAttribute(
        "placeholder",
        "Filter 1 table and 1 view…",
      );
      await shot(`${c.id} explorer views heading`);

      await tableRow(page, "a_items_view").click();
      await expect(page.getByTestId("explorer-output")).toContainText("alpha");
    } finally {
      await run(`DROP VIEW IF EXISTS ${name("a_items_view")}`);
    }
  });
}

// req: explorer, sidebar, width
// req: explorer, sidebar, reset width
// req: explorer, sidebar, remembered
test("sidebar width is draggable and remembered", async ({ page, seeds, shot }) => {
  // The Tables sidebar resizes from its right edge so long names need not be
  // truncated. The width is remembered per view and survives a reload; the
  // reset control puts it back to the default.
  await connect(page, DUCK, await seeds.duckdbLongNames());
  await page.getByTestId("nav-explorer").click();

  const aside = page.getByTestId("explorer-tables");
  await expect(aside).toBeVisible();
  await expect(aside).toHaveAttribute("data-width", String(DEFAULT_WIDTH));
  // No reset control while the sidebar is still at its default width.
  await expect(page.getByTestId("explorer-sidebar-reset")).toHaveCount(0);

  // The longest name doesn't fit the default width — the reason to resize.
  const longest = tableRow(page, "warehouse_shipment_reconciliation_log").locator("span").first();
  const truncated = () => longest.evaluate((e) => e.scrollWidth > e.clientWidth);
  expect(await truncated(), "expected truncation").toBe(true);
  await shot("explorer sidebar default width");

  // Drag the handle 120px to the right. Its centre sits on the panel's right
  // edge, so the dragged width is the default plus the travel.
  const box = (await page.getByTestId("explorer-sidebar-resize").boundingBox())!;
  const midY = box.y + box.height / 2;
  const centreX = box.x + box.width / 2;
  await page.mouse.move(centreX, midY);
  await page.mouse.down();
  await page.mouse.move(centreX + 120, midY, { steps: 10 });
  await page.mouse.up();
  await expect(aside).toHaveAttribute("data-width", String(DEFAULT_WIDTH + 120));
  // ...and now it does fit: the whole point of the drag.
  expect(await truncated(), "still truncated").toBe(false);
  await shot("explorer sidebar widened");

  // Remembered in the session, so it survives a reload.
  await page.reload({ waitUntil: "networkidle" });
  await expect(aside).toHaveAttribute("data-width", String(DEFAULT_WIDTH + 120));

  // Arrow keys nudge it; the reset control restores the default and then hides.
  await page.getByTestId("explorer-sidebar-resize").press("ArrowRight");
  await expect(aside).toHaveAttribute("data-width", String(DEFAULT_WIDTH + 136));
  await page.getByTestId("explorer-sidebar-reset").click();
  await expect(aside).toHaveAttribute("data-width", String(DEFAULT_WIDTH));
  await expect(page.getByTestId("explorer-sidebar-reset")).toHaveCount(0);
});

// req: explorer, rows, loading
test("panels show loaders until data arrives", async ({ duckPage: page, shot }) => {
  // Already on the explorer, so reload to refetch the list with the response held back.
  await page.route("**/api/db/tables", hold(500));
  await page.reload();
  await expect(page.getByTestId("explorer-tables-loading")).toBeVisible();
  await shot("explorer tables loading");
  await expect(tableRow(page, "items")).toBeVisible();
  await page.unrouteAll({ behavior: "ignoreErrors" });

  await page.route("**/api/db/query", hold(500));
  await tableRow(page, "items").click();
  await expect(page.getByTestId("explorer-rows-loading")).toBeVisible();
  await shot("explorer rows loading");
  await expect(page.getByTestId("explorer-output")).toBeVisible();
  await expect(page.getByTestId("explorer-rows-loading")).toHaveCount(0);
  // Drop any handler still holding a response, so page close doesn't race it.
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

// req: explorer, tables, copy
test("table copy puts the name on the clipboard", async ({ page, context, seeds }) => {
  // Each table row's copy icon copies its name without opening the table.
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await connect(page, DUCK, await seeds.duckdb());

  await tableRow(page, "items").locator("xpath=..").getByTestId("explorer-table-copy").click();

  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe("items");
  await expect(page).not.toHaveURL(/table=/);
});

// req: explorer, sidebar, search
// req: explorer, sidebar, enter
// req: explorer, sidebar, no match
test("table filter narrows the sidebar", async ({ page, seeds }) => {
  // Typing in the sidebar search narrows the list case-insensitively; Enter
  // opens the first match, and a miss says so.
  await connect(page, DUCK, await seeds.duckdbLongNames());
  const tables = page.getByTestId("explorer-table");
  await expect(tables).toHaveCount(3);

  const search = page.getByTestId("explorer-table-filter");
  await search.fill("SALES");
  await expect(tables).toHaveCount(1);
  await expect(tables.first()).toHaveAttribute("data-table", "sales_reporting_monthly_rollup");

  await search.press("Enter");
  await expect(page).toHaveURL(/table=sales_reporting_monthly_rollup/);

  await search.fill("nope");
  await expect(tables).toHaveCount(0);
  await expect(page.getByTestId("explorer-table-filter-empty")).toBeVisible();

  await search.fill("");
  await expect(tables).toHaveCount(3);
});

// req: graph, neighbourhood, replace
// req: explorer, row graph, opens
// req: explorer, row graph, pick
// req: explorer, row graph, click
// req: explorer, row graph, node
// req: explorer, row graph, relationship
// req: explorer, row graph, table alone
// req: explorer, row graph, mark
// req: explorer, row graph, unlinked
// req: explorer, row graph, view kept
test("a Postgres table page draws a picked row's linked rows", async ({ page, seeds, shot }) => {
  const db = await seeds.pgDb();
  await dbExec(
    "postgres",
    db,
    "DROP TABLE IF EXISTS qv_sales, qv_books, qv_authors, qv_notes, qv_tags",
    "CREATE TABLE qv_authors (id int PRIMARY KEY, name text)",
    "CREATE TABLE qv_books (id int PRIMARY KEY, title text, author_id int CONSTRAINT qv_books_author_fkey REFERENCES qv_authors(id))",
    "CREATE TABLE qv_notes (body text)",
    "INSERT INTO qv_authors VALUES (1, 'Ada'), (2, 'Ben')",
    "INSERT INTO qv_books VALUES (10, 'Tides', 1), (11, 'Salt', 1), (12, 'Orphan', NULL)",
    "INSERT INTO qv_notes VALUES ('no key')",
    "CREATE TABLE qv_tags (id int PRIMARY KEY, label text)", // keyed, but no foreign key links it
    "INSERT INTO qv_tags VALUES (1, 'unlinked')",
    // A partitioned table: Postgres keeps its foreign key once more per partition.
    "CREATE TABLE qv_sales (id int PRIMARY KEY, title text, ref bigint, amount numeric(12,2), author_id int REFERENCES qv_authors(id)) PARTITION BY HASH (id)",
    "CREATE TABLE qv_sales_p0 PARTITION OF qv_sales FOR VALUES WITH (MODULUS 1, REMAINDER 0)",
    "INSERT INTO qv_sales VALUES (20, 'First sale', 9007199254740993, 1234.50, 2)",
  );
  await connect(page, PG, db);
  await page.getByTestId("nav-explorer").click();
  const [graph, output, details] = [page.getByTestId("qv-graph"), page.getByTestId("explorer-output"), page.getByTestId("qv-details")];
  const view = (name: string) => page.getByTestId(`qv-view-${name}`);
  /** Click the drawn node or relationship `id`. */
  const clickDrawn = async (id: string) => {
    await expect(graph).toHaveAttribute("data-positions", /./);
    const at = JSON.parse((await graph.getAttribute("data-positions"))!)[id];
    expect(at, `${id} is not drawn`).toBeTruthy();
    await graph.click({ position: at });
  };

  // Opens on Table: the usual table, no graph.
  await tableRow(page, "qv_authors").click();
  await expect(view("table")).toHaveAttribute("aria-pressed", "true");
  await expect(output).toContainText("Ada");
  await expect(graph).toHaveCount(0);
  await expect(page.getByTestId("qv-nodes")).toHaveCount(0);
  await expect(page.getByTestId("fields-count")).toHaveText("2/2");
  // Both authors are referenced, so both rows carry the graph mark.
  const marks = output.getByTestId("qv-row-linked");
  await expect(marks).toHaveCount(2);
  await shot("postgres explorer: a table page opens on Table");

  // Picking Ada draws her and the two books that reference her.
  await output.locator("tbody tr", { hasText: "Ada" }).click();
  await view("both").click();
  await expect(graph).toHaveAttribute("data-nodes", "3");
  await expect(graph).toHaveAttribute("data-edges", "2");
  await expect(details).toContainText("qv_authors");
  await expect(details).toContainText("Ada");
  const [t, g] = [await output.boundingBox(), await graph.boundingBox()];
  expect(t!.x).toBeLessThan(g!.x);
  await shot("postgres explorer: Ada and her books");

  // A relationship is named after its constraint, from the book to the author.
  await clickDrawn('["qv_books_author_fkey",["qv_books","10"],["qv_authors","1"]]');
  await expect(details).toContainText("qv_books_author_fkey");
  await expect(details).toContainText("Tides → Ada");
  await shot("postgres explorer: a foreign key's details");

  // Ben's sale is one node though its table is partitioned, with the values its own page shows.
  // Picking Ben draws his in place of Ada's.
  await output.locator("tbody tr", { hasText: "Ben" }).click();
  await expect(graph).toHaveAttribute("data-nodes", "2");
  await expect(graph).toHaveAttribute("data-edges", "1");
  await clickDrawn('["qv_sales","20"]');
  await expect(details).toContainText("9007199254740993");
  await expect(details).toContainText("1234.50");
  await expect(details).toHaveText(/id.*title.*ref.*amount.*author_id/s); // the table's column order
  await shot("postgres explorer: Ben's sale added");

  // A row with a NULL foreign key is drawn alone, without an error.
  await tableRow(page, "qv_books").click();
  await expect(output).toContainText("Orphan");
  // Tides and Salt reference an author; Orphan links to nothing.
  await expect(marks).toHaveCount(2);
  await expect(output.locator("tbody tr", { hasText: "Orphan" }).getByTestId("qv-row-linked")).toHaveCount(0);
  await shot("postgres explorer: Orphan links to nothing, so it has no icon");
  await view("graph").click();
  await expect(page.getByTestId("qv-graph-empty")).toBeVisible();
  await view("both").click();
  await output.locator("tbody tr", { hasText: "Orphan" }).click();
  await expect(graph).toHaveAttribute("data-nodes", "1");
  await expect(graph).toHaveAttribute("data-edges", "0");
  await expect(page.getByTestId("qv-around-error")).toHaveCount(0);

  // Tides brings its author; clicking the author brings her other book.
  await output.locator("tbody tr", { hasText: "Tides" }).click();
  await expect(graph).toHaveAttribute("data-nodes", "2"); // Tides, Ada
  await expect(graph).toHaveAttribute("data-edges", "1");
  await clickDrawn('["qv_authors","1"]');
  await expect(graph).toHaveAttribute("data-nodes", "3");
  await expect(graph).toHaveAttribute("data-edges", "2");
  await view("graph").click();
  await shot("postgres explorer: walked from a book to its author");

  // A table without a primary key keeps the table alone.
  await tableRow(page, "qv_notes").click();
  await expect(output).toContainText("no key");
  await expect(marks).toHaveCount(0);

  // So does a keyed table that no foreign key links.
  await tableRow(page, "qv_tags").click();
  await expect(output).toContainText("unlinked");
  await expect(view("table")).toHaveCount(0);

  // Past them, the chosen view is still there.
  await tableRow(page, "qv_books").click();
  await expect(view("graph")).toHaveAttribute("aria-pressed", "true");
});

// req: graph, legend, width
test("a long name does not widen the legend", async ({ page, seeds, shot }) => {
  const db = await seeds.pgDb();
  const [shelves, books] = ["qv_shelves_of_every_branch_and_every_warehouse", "qv_legend_books"];
  await dbExec(
    "postgres",
    db,
    `DROP TABLE IF EXISTS ${books}, ${shelves}`,
    `CREATE TABLE ${shelves} (id int PRIMARY KEY, name text)`,
    `CREATE TABLE ${books} (id int PRIMARY KEY, title text, shelf_id int REFERENCES ${shelves}(id))`,
    `INSERT INTO ${shelves} VALUES (1, 'North')`,
    `INSERT INTO ${books} VALUES (1, 'Maps', 1)`,
  );
  await connect(page, PG, db);
  await page.getByTestId("nav-explorer").click();
  await tableRow(page, shelves).click();
  await page.getByTestId("explorer-output").locator("tbody tr", { hasText: "North" }).click();
  await page.getByTestId("qv-view-both").click();
  const [graph, legend] = [page.getByTestId("qv-graph"), page.getByTestId("qv-graph-legend")];
  await expect(graph).toHaveAttribute("data-nodes", "2");

  // The long table name is cut, and whole on hover.
  const name = legend.getByTitle(shelves);
  await expect(name).toHaveText(shelves);
  expect(await name.evaluate((el) => el.scrollWidth > el.clientWidth)).toBe(true);
  const [canvas, corner] = [(await graph.boundingBox())!, (await legend.boundingBox())!];
  expect(corner.width).toBeLessThanOrEqual(canvas.width * 0.4 + 1);
  await shot("postgres explorer: a long name in the legend");
});

// req: explorer, row graph, opens
// req: explorer, row graph, pick
// req: explorer, row graph, node
// req: explorer, row graph, relationship
// req: explorer, row graph, table alone
// req: explorer, row graph, mark
test("a MySQL table page draws a picked row's linked rows", async ({ page, seeds, shot }) => {
  const db = await seeds.myDb();
  await dbExec(
    "mysql",
    db,
    "DROP TABLE IF EXISTS qv_books, qv_authors, qv_tags",
    "CREATE TABLE qv_authors (id bigint unsigned PRIMARY KEY, name varchar(20))",
    // A composite key, one part text in a collation other than the server's.
    "CREATE TABLE qv_books (code varchar(10) COLLATE utf8mb4_unicode_ci, ed int, title varchar(20), author_id bigint unsigned, PRIMARY KEY (code, ed), CONSTRAINT qv_books_author FOREIGN KEY (author_id) REFERENCES qv_authors(id))",
    "CREATE TABLE qv_tags (id int PRIMARY KEY, label varchar(20))", // keyed, but no foreign key links it
    "INSERT INTO qv_authors VALUES (18446744073709551615, 'Ada'), (2, 'Ben')",
    "INSERT INTO qv_books VALUES ('it''s', 1, 'Tides', 18446744073709551615), ('salt', 2, 'Salt', 18446744073709551615), ('none', 1, 'Orphan', NULL)",
    "INSERT INTO qv_tags VALUES (1, 'unlinked')",
  );
  await connect(page, MY, db);
  await page.getByTestId("nav-explorer").click();
  const [graph, output, details] = [page.getByTestId("qv-graph"), page.getByTestId("explorer-output"), page.getByTestId("qv-details")];
  const view = (name: string) => page.getByTestId(`qv-view-${name}`);
  const marks = output.getByTestId("qv-row-linked");

  // Opens on Table; only Ada is referenced, so only her row carries the mark.
  await tableRow(page, "qv_authors").click();
  await expect(view("table")).toHaveAttribute("aria-pressed", "true");
  await expect(output).toContainText("Ada");
  await expect(marks).toHaveCount(1);
  await expect(output.locator("tbody tr", { hasText: "Ben" }).getByTestId("qv-row-linked")).toHaveCount(0);
  await shot("mysql explorer: a table page opens on Table");

  // Picking Ada draws her and the two books that reference her.
  await output.locator("tbody tr", { hasText: "Ada" }).click();
  await view("both").click();
  await expect(graph).toHaveAttribute("data-nodes", "3");
  await expect(graph).toHaveAttribute("data-edges", "2");
  await expect(details).toContainText("18446744073709551615");

  // A relationship from a composite, quoted key to the author.
  await expect(graph).toHaveAttribute("data-positions", /./);
  const at = JSON.parse((await graph.getAttribute("data-positions"))!);
  const edge = `["qv_books_author",["qv_books","it's","1"],["qv_authors","18446744073709551615"]]`;
  expect(at[edge], `${edge} is not drawn`).toBeTruthy();
  await graph.click({ position: at[edge] });
  await expect(details).toContainText("qv_books_author");
  await expect(details).toContainText("Tides → Ada");
  await shot("mysql explorer: Ada and her books");

  // The books page marks the two with an author; picking one draws it and Ada.
  await tableRow(page, "qv_books").click();
  await expect(output).toContainText("Orphan");
  await expect(marks).toHaveCount(2);
  await view("both").click();
  await output.locator("tbody tr", { hasText: "Tides" }).click();
  await expect(graph).toHaveAttribute("data-nodes", "2");
  await expect(details).toHaveText(/code.*ed.*title.*author_id/s); // the table's column order

  // A keyed table that no foreign key links keeps the table alone.
  await tableRow(page, "qv_tags").click();
  await expect(output).toContainText("unlinked");
  await expect(view("table")).toHaveCount(0);
});

// req: explorer, agent, graph
// req: explorer, agent, graph, aggregate view
// req: explorer, row graph, view kept
// req: session, link, graph
// req: session, link, graph, cleared
test("an agent opens a table on a row's graph", async ({ page, context, seeds, baseURL, shot }) => {
  const db = await seeds.pgDb();
  await dbExec(
    "postgres",
    db,
    "DROP TABLE IF EXISTS qv_dishes, qv_chefs",
    "CREATE TABLE qv_chefs (id int PRIMARY KEY, name text)",
    "CREATE TABLE qv_dishes (id int PRIMARY KEY, title text, chef_id int REFERENCES qv_chefs(id))",
    "INSERT INTO qv_chefs SELECT i, 'Chef ' || i FROM generate_series(1, 150) i",
    "INSERT INTO qv_dishes VALUES (1, 'Soup', 150), (2, 'Pie', 150), (3, 'Stew', 2)",
  );
  await connect(page, PG, db);
  const session_id = await armRemote(page);
  const open = (args: object) => mcpCall(baseURL!, "open_explorer", { session_id, table: "qv_chefs", ...args });
  const [graph, details, aggregate] = [page.getByTestId("qv-graph"), page.getByTestId("qv-details"), page.getByTestId("qv-aggregate")];

  // Chef 150 is past the first page of 100 rows.
  expect(await open({ view: "graph", row: 150 })).toMatchObject({ ok: true });
  await expect(page.getByTestId("qv-view-graph")).toHaveAttribute("aria-pressed", "true");
  await expect(graph).toHaveAttribute("data-nodes", "3"); // the chef and two dishes
  await expect(details).toContainText("Chef 150");
  await expect(aggregate).toHaveAttribute("aria-checked", "false");
  await shot("explorer: opened by an agent on a row's graph");

  // The URL holds it all, and follows the user: a reload comes back to it.
  const param = (key: string) => new URL(page.url()).searchParams.get(key);
  await aggregate.click();
  await expect.poll(() => param("aggregate")).toBe("true");
  expect([param("view"), param("row")]).toEqual(["graph", '["qv_chefs","150"]']);
  await page.reload();
  await expect(graph).toHaveAttribute("data-nodes", "3");
  await expect(details).toContainText("Chef 150");
  await expect(aggregate).toHaveAttribute("aria-checked", "true");
  await aggregate.click();
  await page.getByTestId("qv-view-both").click();
  await page.getByTestId("explorer-output").locator("tbody tr", { hasText: /Chef 2$/ }).click();
  await expect(graph).toHaveAttribute("data-nodes", "2");
  await page.reload();
  await expect(page.getByTestId("qv-view-both")).toHaveAttribute("aria-pressed", "true");
  await expect(graph).toHaveAttribute("data-nodes", "2");
  await expect(details).toContainText("Chef 2");
  await expect(aggregate).toHaveAttribute("aria-checked", "false");
  // Other rows clear the drawing, and the URL's row; the view stays.
  await page.getByTestId("explorer-next").click();
  await expect(page.getByTestId("qv-graph-empty")).toBeVisible();
  expect([param("view"), param("row")]).toEqual(["both", null]);
  await page.getByTestId("explorer-output").locator("tbody tr", { hasText: "Chef 150" }).click();
  await expect(graph).toHaveAttribute("data-nodes", "3");
  await armRemote(page); // the reloads disarmed it

  // A second push on the open table starts a new drawing, with the switch back off.
  await aggregate.click();
  await expect(aggregate).toHaveAttribute("aria-checked", "true");
  expect(await open({ view: "both", row: 2 })).toMatchObject({ ok: true });
  await expect(page.getByTestId("qv-view-both")).toHaveAttribute("aria-pressed", "true");
  await expect(graph).toHaveAttribute("data-nodes", "2");
  await expect(details).toContainText("Chef 2");
  await expect(aggregate).toHaveAttribute("aria-checked", "false");

  // Without a row it starts empty, over whatever was drawn.
  expect(await open({ view: "both" })).toMatchObject({ ok: true });
  await expect(page.getByTestId("qv-graph-empty")).toBeVisible();
  await expect(details).toHaveCount(0);

  // A push while the table re-runs its rows is not lost when they land.
  const release = await holdRoute(page, "**/api/db/query");
  await page.getByTestId("explorer-refresh").click();
  expect(await open({ view: "both", row: 150 })).toMatchObject({ ok: true });
  await expect.poll(() => param("row")).toBe('["qv_chefs","150"]');
  release();
  await expect(graph).toHaveAttribute("data-nodes", "3");

  // The next table keeps the view, with nothing drawn, and so does this one when picked again.
  for (const name of ["qv_dishes", "qv_chefs"]) {
    await tableRow(page, name).click();
    await expect(page.getByTestId("explorer-table-name")).toHaveText(name);
    await expect(page.getByTestId("qv-view-both")).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByTestId("qv-graph-empty")).toBeVisible();
    await expect(details).toHaveCount(0);
  }

  // So does a tab of the agent's own, where the push waits for the page.
  const { connection } = await mcpCall(baseURL!, "session_info", { session_id });
  const made = await mcpCall(baseURL!, "new_explorer", { session_name: "chef", connection, database: db, table: "qv_chefs", view: "graph", row: 150 });
  expect(made).toMatchObject({ ok: true });
  const tab = await context.newPage();
  await tab.goto(made.url as string);
  await expect(tab.getByTestId("qv-graph")).toHaveAttribute("data-nodes", "3");
  await expect(tab.getByTestId("qv-details")).toContainText("Chef 150");
});

// req: session, link, graph, cleared
test("another database does not draw the row of the last one", async ({ page, seeds }) => {
  const [db, other] = [await seeds.pgDb(), `${await seeds.pgDb()}_other`];
  await dbExec("postgres", "postgres", `DROP DATABASE IF EXISTS ${other} WITH (FORCE)`, `CREATE DATABASE ${other}`);
  for (const at of [db, other]) {
    await dbExec(
      "postgres",
      at,
      "DROP TABLE IF EXISTS qv_shifts, qv_cooks",
      "CREATE TABLE qv_cooks (id int PRIMARY KEY, name text)",
      "CREATE TABLE qv_shifts (id int PRIMARY KEY, cook_id int REFERENCES qv_cooks(id))",
      `INSERT INTO qv_cooks VALUES (1, 'Cook of ${at}')`,
    );
  }
  await connect(page, PG, db);
  await page.getByTestId("nav-explorer").click();
  await tableRow(page, "qv_cooks").click();
  await page.getByTestId("qv-view-both").click();
  await page.getByTestId("explorer-output").locator("tbody tr").click();
  await expect(page.getByTestId("qv-graph")).toHaveAttribute("data-nodes", "1");
  await page.getByTestId("connection-status").click();
  await page.getByTestId("db-select-filter").fill(other);
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("explorer-output")).toContainText(`Cook of ${other}`);
  await expect(page.getByTestId("qv-graph-empty")).toBeVisible();
  await expect(page).not.toHaveURL(/[?&]row=/);
});

// req: explorer, row graph, opens
// req: explorer, row graph, pick
// req: explorer, row graph, sqlite name
// req: explorer, row graph, table alone
// req: explorer, row graph, mark
test("a SQLite table page draws a picked row's linked rows", async ({ page, shot }) => {
  const path = test.info().outputPath("graph.sqlite");
  await dbExec(
    "sqlite",
    path,
    "CREATE TABLE qv_authors (id INTEGER PRIMARY KEY, name TEXT)",
    // A composite key, one part text, and a foreign key naming no column.
    "CREATE TABLE qv_books (code TEXT, ed INT, title TEXT, author_id INTEGER REFERENCES qv_authors, PRIMARY KEY (code, ed))",
    "CREATE TABLE qv_tags (id INTEGER PRIMARY KEY, label TEXT)", // keyed, but no foreign key links it
    "INSERT INTO qv_authors VALUES (1, 'Ada'), (2, 'Ben')",
    "INSERT INTO qv_books VALUES ('it''s', 1, 'Tides', 1), ('salt', 2, 'Salt', 1), ('none', 1, 'Orphan', NULL)",
    "INSERT INTO qv_tags VALUES (1, 'unlinked')",
  );
  await connect(page, SQ, path);
  await page.getByTestId("nav-explorer").click();
  const [graph, output, details] = [page.getByTestId("qv-graph"), page.getByTestId("explorer-output"), page.getByTestId("qv-details")];
  const view = (name: string) => page.getByTestId(`qv-view-${name}`);
  const marks = output.getByTestId("qv-row-linked");

  // Opens on Table; only Ada is referenced, so only her row carries the mark.
  await tableRow(page, "qv_authors").click();
  await expect(view("table")).toHaveAttribute("aria-pressed", "true");
  await expect(output).toContainText("Ada");
  await expect(marks).toHaveCount(1);
  await shot("sqlite explorer: a table page opens on Table");

  // Picking Ada draws her and the two books that reference her, the key named as Postgres would.
  await output.locator("tbody tr", { hasText: "Ada" }).click();
  await view("both").click();
  await expect(graph).toHaveAttribute("data-nodes", "3");
  await expect(graph).toHaveAttribute("data-edges", "2");
  await expect(graph).toHaveAttribute("data-positions", /./);
  const at = JSON.parse((await graph.getAttribute("data-positions"))!);
  const edge = `["qv_books_author_id_fkey",["qv_books","it's","1"],["qv_authors","1"]]`;
  expect(at[edge], `${edge} is not drawn`).toBeTruthy();
  await graph.click({ position: at[edge] });
  await expect(details).toContainText("Tides → Ada");
  await shot("sqlite explorer: Ada and her books");

  // The books page marks the two with an author.
  await tableRow(page, "qv_books").click();
  await expect(output).toContainText("Orphan");
  await expect(marks).toHaveCount(2);

  // A keyed table that no foreign key links keeps the table alone.
  await tableRow(page, "qv_tags").click();
  await expect(output).toContainText("unlinked");
  await expect(view("table")).toHaveCount(0);
});
