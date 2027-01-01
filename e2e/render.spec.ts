// `queryview render`: the file it writes, opened from disk with no server.
import { execFile } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { promisify } from "node:util";
import type { Page, TestInfo } from "@playwright/test";
import { NEO_HOST, NEO_PASSWORD, NEO_PORT, NEO_USER, VENV_BIN, dbExec, expect, test } from "./fixtures";

// Render with one environment connection, `c`, in a store of the test's own.
async function render(info: TestInfo, c: Record<string, string>, ...args: string[]): Promise<string> {
  const out = info.outputPath("out.html");
  const fields = Object.entries({ NAME: "c", ...c }).map(([k, v]) => [`QV_CONNECTION_0_${k}`, v]);
  await promisify(execFile)(
    join(VENV_BIN, "python"),
    ["-m", "queryview", "render", "--connection", "c", "--out", out, ...args],
    { cwd: info.outputDir, env: { ...process.env, ...Object.fromEntries(fields), DATA_DIR: info.outputPath("data") } },
  );
  return out;
}

async function sqlite(info: TestInfo, ...stmts: string[]): Promise<Record<string, string>> {
  const path = info.outputPath("shop.sqlite");
  await dbExec("sqlite", path, ...stmts);
  return { TYPE: "sqlite", PATH: path };
}

// Open the file; what it asked the network for and every error it logged.
async function open(page: Page, path: string): Promise<string[]> {
  const faults: string[] = [];
  page.on("request", (r) => /^(https?|wss?):/.test(r.url()) && faults.push(r.url()));
  page.on("console", (m) => m.type() === "error" && faults.push(m.text()));
  page.on("pageerror", (e) => faults.push(String(e)));
  await page.goto(pathToFileURL(path).href);
  return faults;
}

const ITEMS = [
  "create table items (id integer, name text)",
  "with recursive n(i) as (select 1 union all select i + 1 from n where i < 120) " +
    "insert into items select i, 'item ' || i from n",
];

// req: render, script, grid
// req: render, script, paging
// req: render, script, last page
// req: render, script, csv
test("a rendered script shows, pages and downloads its rows", async ({ page }, info) => {
  const c = await sqlite(info, ...ITEMS);
  const faults = await open(page, await render(info, c, "--script", "select * from items; select 7 as seven"));

  await expect(page.getByRole("heading")).toHaveText(["select * from items", "select 7 as seven"]);
  const first = page.locator("qv-select-view").first();
  const rows = first.getByTestId("qv-results").locator("tbody tr");
  await expect(rows).toHaveCount(100);
  await expect(rows.first()).toContainText("item 1");
  await expect(page.locator("qv-select-view").nth(1).getByTestId("qv-results")).toContainText("seven");
  // As tall as the widget allows, not the few rows it takes in a dashboard.
  expect((await first.getByTestId("qv-results").boundingBox())!.height).toBeGreaterThan(300);

  // Seven fits on one page; of the two pages of items only the first has a next one.
  const single = page.locator("qv-select-view").nth(1);
  await expect(single.getByTestId("qv-next")).toBeDisabled();
  await expect(single.getByTestId("qv-prev")).toBeDisabled();
  await first.getByTestId("qv-next").click();
  await expect(rows).toHaveCount(20);
  await expect(first.getByTestId("qv-next")).toBeDisabled();
  await expect(first.getByTestId("qv-prev")).toBeEnabled();
  await expect(rows.first()).toContainText("item 101");

  const download = page.waitForEvent("download");
  await first.getByTestId("qv-csv").click();
  const csv = readFileSync(await (await download).path(), "utf8");
  expect(csv.split("\n").slice(0, 2)).toEqual(["id,name", "101,item 101"]);

  await first.getByTestId("qv-fields").click();
  await first.getByTestId("fields-menu").click();
  await first.locator('[data-testid="field-toggle"][data-col="id"]').click();
  await expect(first.getByTestId("qv-results").locator("thead th")).toHaveText(["name"]);
  expect(faults).toEqual([]);
});

// req: render, script, embedded
test("a rendered file works in a sandboxed frame of another page", async ({ page }, info) => {
  const c = await sqlite(info, ...ITEMS);
  const html = readFileSync(await render(info, c, "--script", "select * from items"), "utf8");
  const host = info.outputPath("host.html");
  const doc = html.replaceAll("&", "&amp;").replaceAll('"', "&quot;");
  writeFileSync(host, `<iframe sandbox="allow-scripts" width="900" height="700" srcdoc="${doc}"></iframe>`);
  await page.goto(pathToFileURL(host).href);
  const frame = page.frameLocator("iframe");
  await frame.getByTestId("qv-next").click();
  await expect(frame.getByTestId("qv-results")).toContainText("item 101");
});

// req: render, script, sort
test("a rendered grid sorts numbers as numbers, empty values last", async ({ page }, info) => {
  // Past 2^53 an integer is text in the file; the two big ones are equal as JavaScript numbers.
  const c = await sqlite(
    info,
    "create table t (n integer)",
    "insert into t values (10), (null), (9007199254740993), (9), (9007199254740992)",
  );
  const faults = await open(page, await render(info, c, "--script", "select n from t"));
  const cells = page.getByTestId("qv-results").locator("tbody td:first-child");
  await expect(cells).toHaveCount(5);
  await page.getByTestId("qv-fields").click();
  await page.getByTestId("orderby-menu").click();
  await page.locator('[data-testid="orderby-add"][data-col="n"]').click();
  const shown = async () => cells.allTextContents();
  await expect.poll(shown).toEqual(["9", "10", "9007199254740992", "9007199254740993", ""]);
  await page.getByTestId("orderby-dir").click();
  await expect.poll(shown).toEqual(["9007199254740993", "9007199254740992", "10", "9", ""]);
  expect(faults).toEqual([]);
});

// req: render, script, sort
test("infinities and NaN keep a rendered column in number order", async ({ page }, info) => {
  const path = info.outputPath("m.duckdb");
  await dbExec(
    "duckdb",
    path,
    "create table t (n double)",
    "insert into t values ('nan'), (9), (null), ('inf'), (10), ('-inf')",
  );
  await open(page, await render(info, { TYPE: "duckdb", PATH: path }, "--script", "select n from t"));
  await page.getByTestId("qv-fields").click();
  await page.getByTestId("orderby-menu").click();
  await page.locator('[data-testid="orderby-add"][data-col="n"]').click();
  const cells = page.getByTestId("qv-results").locator("tbody td:first-child");
  await expect(cells).toHaveText(["-inf", "9", "10", "inf", "nan", ""]);
});

// req: render, script, graph
test("a rendered Cypher result is a graph beside its table", async ({ page, seeds }, info) => {
  await seeds.graph();
  const c = { TYPE: "neo4j", HOST: NEO_HOST, PORT: NEO_PORT, USERNAME: NEO_USER, PASSWORD: NEO_PASSWORD };
  const cypher = "MATCH (a:QvPerson)-[r:KNOWS]->(b:QvPerson) RETURN a, r, b";
  const faults = await open(page, await render(info, c, "--database", "neo4j", "--script", cypher));
  await page.getByTestId("qv-view-both").click();
  await expect(page.getByTestId("qv-nodes")).toContainText("Chloe");
  await expect(page.getByTestId("qv-edges")).toContainText("KNOWS");
  await expect(page.locator("canvas").first()).toBeVisible();
  expect(faults).toEqual([]);
});

// req: render, explorer, rows
// req: render, explorer, linked
test("a rendered Explorer page shows a table and its linked rows", async ({ page }, info) => {
  const c = await sqlite(
    info,
    "create table authors (id integer primary key, name text)",
    "create table books (id integer primary key, title text, author_id integer references authors(id))",
    "insert into authors values (1, 'Ada'), (2, 'Ben')",
    "insert into books values (1, 'Maps', 1), (2, 'Tides', 1), (3, 'Bread', 2)",
  );
  const url = "/explorer?table=books&where=id > 1&order=id:desc&field=title";
  const faults = await open(page, await render(info, c, "--explorer", `http://localhost:8312${url}`));
  await expect(page.getByRole("heading")).toHaveText(["books", "Linked rows"]);
  const [grid, linked] = [page.locator("qv-select-view").nth(0), page.locator("qv-select-view").nth(1)];
  await expect(grid.getByTestId("qv-results").locator("tbody td:first-child")).toHaveText(["Bread", "Tides"]);
  await linked.getByTestId("qv-view-both").click();
  await expect(linked.getByTestId("qv-nodes")).toContainText("Ada");
  await expect(linked.getByTestId("qv-edges")).toContainText("books_author_id_fkey");
  await expect(linked.getByTestId("qv-nodes")).not.toContainText("Maps");
  expect(faults).toEqual([]);
});
