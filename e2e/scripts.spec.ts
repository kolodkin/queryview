// The Scripts page (`/scripts`): a flat SQL textbox that runs a `;`-separated
// script as written — writes included — leaving one status line and, when the
// last statement returned rows, a results table, for every driver (same seeds
// as drivers.spec.ts); and the header that saves scripts by name.
import { copyFileSync, existsSync, mkdirSync, readFileSync } from "node:fs";
import type { Page } from "@playwright/test";
import {
  CASES,
  CH,
  DUCK,
  type DriverCase,
  armRemote,
  caseById,
  chDb,
  chExec,
  api,
  connect,
  dbExec,
  dropScript,
  expect,
  gitConfigured,
  mcpCall,
  committedText,
  saveScriptAs,
  sessionId,
  switchWorkspace,
  test,
  uid,
} from "./fixtures";

// A table the write round-trip creates: unique per run, so parallel workers
// sharing one database server never collide; dropTable cleans it up.
const DDL: Record<string, string> = {
  clickhouse: "CREATE TABLE {t} (id UInt32, name String) ENGINE = MergeTree ORDER BY id",
  postgres: "CREATE TABLE {t} (id integer, name text)",
  mysql: "CREATE TABLE {t} (id INT, name TEXT)",
  duckdb: "CREATE TABLE {t} (id INTEGER, name TEXT)",
  sqlite: "CREATE TABLE {t} (id INTEGER, name TEXT)",
};
// A temporary table: it lives on the run's connection (ClickHouse: its session).
const TEMP_DDL: Record<string, string> = {
  clickhouse: "CREATE TEMPORARY TABLE {t} (x UInt8)",
  postgres: "CREATE TEMP TABLE {t} (x integer)",
  mysql: "CREATE TEMPORARY TABLE {t} (x INT)",
  duckdb: "CREATE TEMP TABLE {t} (x INTEGER)",
  sqlite: "CREATE TEMP TABLE {t} (x INTEGER)",
};

const uniqueTable = (prefix: string) => `${prefix}_${uid()}`;

/** Drop a table the test created, straight on the server, whatever state the
 * UI was left in. */
async function dropTable(c: DriverCase, seed: string, table: string): Promise<void> {
  const sql = `DROP TABLE IF EXISTS ${table}`;
  if (c.id === "clickhouse") await chExec(`DROP TABLE IF EXISTS ${chDb()}.${table}`);
  else await dbExec(c.id as "postgres" | "mysql" | "duckdb" | "sqlite", seed, sql);
}

async function openScriptsPage(page: Page): Promise<void> {
  await page.getByTestId("nav-scripts").click();
  await expect(page.getByTestId("scripts-page")).toBeVisible();
}

for (const c of CASES) {
  // req: scripts, run, all
  // req: scripts, rows, last
  // req: scripts, rows, count
  // req: scripts, run, current
  test(`run all writes and shows the last select [${c.id}]`, async ({ page, seeds, shot }) => {
    const seed = await seeds[c.seed]();
    const table = uniqueTable("qv_sql");
    try {
      await connect(page, c, seed);
      await openScriptsPage(page);

      const select = `SELECT id, name FROM ${table} ORDER BY id`;
      const script = `${DDL[c.id].replace("{t}", table)};\nINSERT INTO ${table} (id, name) VALUES (1, 'one'), (2, 'two');\n${select}`;
      await page.getByTestId("scripts-input").fill(script);
      await shot(`${c.id} script typed`);
      await page.getByTestId("scripts-run-all").click();

      // One status line for the run: how much ran, what the last statement left.
      const status = page.getByTestId("scripts-status");
      await expect(status).toContainText("3 statements");
      await expect(status).toContainText("2 rows");
      await expect(status).toContainText("ms");
      // The last statement returned rows: they're the table below the textbox.
      const output = page.getByTestId("scripts-output");
      await expect(output.locator("table thead th")).toContainText(["id", "name"]);
      await expect(output).toContainText("one");
      await expect(output).toContainText("two");
      await shot(`${c.id} script results`);

      // Run just the DROP under the cursor.
      const textarea = page.getByTestId("scripts-input");
      await expect(textarea).toHaveValue(script);
      await textarea.focus();
      await textarea.press("End"); // the cursor lands at the very end after focus
      await textarea.press("Control+End");
      await textarea.pressSequentially(`;\nDROP TABLE ${table}`);
      await page.getByTestId("scripts-run-current").click();
      await expect(status).not.toContainText("statements");
      await expect(status).toContainText("ms");
      await expect(page.getByTestId("scripts-output")).toHaveCount(0);
    } finally {
      await dropTable(c, seed, table);
    }
  });

  // req: scripts, run, one connection
  test(`statements share the run's connection [${c.id}]`, async ({ page, seeds }) => {
    // A temporary table made by one statement is there for the next: the run
    // is one connection (one server session on ClickHouse).
    await connect(page, c, await seeds[c.seed]());
    await openScriptsPage(page);

    const table = uniqueTable("qv_tmp");
    await page
      .getByTestId("scripts-input")
      .fill(`${TEMP_DDL[c.id].replace("{t}", table)}; INSERT INTO ${table} VALUES (7); SELECT x FROM ${table}`);
    await page.getByTestId("scripts-run-all").click();
    await expect(page.getByTestId("scripts-status")).toContainText("3 statements · 1 row");
    await expect(page.getByTestId("scripts-output")).toContainText("7");
  });
}

// req: scripts, rows, subquery
test("clickhouse row cap leaves subqueries alone", async ({ page, seeds }) => {
  // The cap is a setting on the ClickHouse session; it must bound only the
  // statement's own result, never what a subquery feeds it.
  await connect(page, CH, await seeds.testDb());
  await openScriptsPage(page);

  await page.getByTestId("scripts-input").fill("SELECT count() AS n FROM (SELECT number FROM numbers(200000))");
  await page.getByTestId("scripts-run-all").click();
  await expect(page.getByTestId("scripts-output")).toContainText("200000");
});

// req: scripts, errors, named
// req: scripts, errors, marked
// req: scripts, run, all
test("run all stops at the first failing statement", async ({ duckPage: page, shot }) => {
  await openScriptsPage(page);

  await page.getByTestId("scripts-input").fill("SELECT 1 AS a; SELECT * FROM no_such_table; SELECT 2 AS b");
  await page.getByTestId("scripts-input").press("ControlOrMeta+Shift+Enter");

  // The second statement failed: the line says which and why, and the
  // statement itself is marked red in the textbox.
  const status = page.getByTestId("scripts-status");
  await expect(status).toHaveAttribute("data-ok", "false");
  await expect(status).toContainText("Statement #2 Failed - ");
  await expect(status).toContainText("no_such_table");
  await expect(status).not.toContainText("SELECT * FROM no_such_table");
  const mark = page.getByTestId("scripts-failed-mark");
  await expect(mark).toHaveText("SELECT * FROM no_such_table");
  await shot("failing statement marked");
  // Clicking into the textbox (to fix it) clears the mark — a keyboard run
  // leaves the focus there, so a click or a keystroke is what clears it.
  await page.getByTestId("scripts-input").click();
  await expect(mark).toHaveCount(0);
  // The last statement run failed, so there is no table to show.
  await expect(page.getByTestId("scripts-output")).toHaveCount(0);
});

// req: scripts, run, current
// req: scripts, run, selection
test("run current runs the statement under the cursor", async ({ duckPage: page }) => {
  await openScriptsPage(page);

  const textarea = page.getByTestId("scripts-input");
  const headers = page.getByTestId("scripts-output").locator("table thead th");
  await textarea.fill("SELECT 1 AS a;\nSELECT * FROM no_such_table;\nSELECT 2 AS b");
  // Put the cursor inside the last statement and run it alone.
  await textarea.evaluate((el: HTMLTextAreaElement) => el.setSelectionRange(el.value.length - 3, el.value.length - 3));
  await textarea.press("ControlOrMeta+Enter");
  await expect(page.getByTestId("scripts-status")).toContainText("1 row");
  await expect(headers).toContainText(["b"]);

  // A selection wins over the cursor.
  await textarea.evaluate((el: HTMLTextAreaElement) => el.setSelectionRange(0, el.value.indexOf(";")));
  await page.getByTestId("scripts-run-current").click();
  await expect(headers).toContainText(["a"]);
});

// req: scripts, session, text
// req: scripts, session, results
test("sql text is remembered and results are not", async ({ duckPage: page }) => {
  await openScriptsPage(page);

  const script = "SELECT 1 AS a;\nSELECT 2 AS b";
  const textarea = page.getByTestId("scripts-input");
  await textarea.fill(script);
  await page.getByTestId("scripts-run-all").click();
  await expect(page.getByTestId("scripts-status")).toContainText("2 statements");

  await textarea.blur();
  await page.reload({ waitUntil: "networkidle" });
  await expect(textarea).toHaveValue(script);
  await expect(page.getByTestId("scripts-status")).toHaveCount(0);
  await expect(page.getByTestId("scripts-output")).toHaveCount(0);
});

// req: scripts, editor, sizes
// req: scripts, editor, min
test("textarea sizes collapse and expand", async ({ duckPage: page, shot }) => {
  // Min collapses the textbox so the results get the room; the other steps
  // set its height in rows. The text survives every step.
  await openScriptsPage(page);

  const textarea = page.getByTestId("scripts-input");
  await textarea.fill("SELECT 1 AS a");
  await page.getByTestId("scripts-run-all").click();
  await expect(page.getByTestId("scripts-output")).toBeVisible();

  await page.getByTestId("scripts-size-min").click();
  expect((await textarea.boundingBox())!.height).toBeLessThan(4); // just its (transparent) border
  await expect(page.getByTestId("scripts-output")).toBeVisible();
  await shot("textbox collapsed");

  await page.getByTestId("scripts-size-xl").click();
  await expect(textarea).toHaveAttribute("rows", "28");
  await expect(textarea).toHaveValue("SELECT 1 AS a");
});

// req: scripts, mysql, comments
// req: scripts, mysql, cap
// req: scripts, rows, cap
test("mysql reads # comments and stops a capped select", async ({ page, seeds }) => {
  await connect(page, caseById("mysql"), await seeds.myDb());
  await openScriptsPage(page);

  // A million rows: the server stops sending them at the cap, and the run's
  // connection is free for the next statement.
  const big = "WITH RECURSIVE s(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM s WHERE n < 1000) SELECT a.n FROM s a, s b";
  const script = `# don't stop here; nor here\n${big};\nSELECT 42 AS after_cap`;
  const textarea = page.getByTestId("scripts-input");
  await textarea.fill(script);
  // From the comment line, Run takes the comment and the statement below it.
  await textarea.evaluate((el: HTMLTextAreaElement) => el.setSelectionRange(3, 3));
  const status = page.getByTestId("scripts-status");
  await page.getByTestId("scripts-run-current").click();
  await expect(status).toContainText("first 100 rows, more exist");

  await page.getByTestId("scripts-run-all").click();
  await expect(status).toContainText("2 statements");
  await expect(status).toHaveAttribute("data-ok", "true");
  await expect(page.getByTestId("scripts-output")).toContainText("42");
});

// req: query, agent, server files
for (const id of ["mysql", "postgres"]) {
  test(`run_query refuses server file writes [${id}]`, async ({ page, seeds, baseURL }) => {
    const c = caseById(id);
    await connect(page, c, await seeds[c.seed]());
    const sessionId = await armRemote(page);
    const mcp = (sql: string) => mcpCall(baseURL!, "run_query", { session_id: sessionId, query: sql });

    const write = id === "mysql" ? "SELECT 1 INTO OUTFILE '/tmp/qv_e2e_refused.csv'" : "COPY (SELECT 1) TO '/tmp/qv_e2e_refused.csv'";
    expect(await mcp(write)).toEqual({ ok: false, message: expect.stringContaining("run_query refuses") });
    // In a string the words are only text.
    expect((await mcp("SELECT 'INTO OUTFILE COPY' AS s")).ok).toBeTruthy();
  });
}

const scriptName = () => `s_${uid()}`;

// req: scripts, save, pick
// req: scripts, save, button
// req: scripts, save, rename
// req: scripts, save, delete
// req: scripts, session, text
test("a script saves, reopens without running, renames and deletes", async ({ duckPage: page, baseURL, shot }) => {
  const name = scriptName();
  const renamed = scriptName();
  const table = `t_${uid()}`;
  const ddl = `CREATE TABLE ${table} (id INTEGER)`;
  try {
    await openScriptsPage(page);
    const input = page.getByTestId("scripts-input");
    const select = page.getByTestId("script-select");

    await input.fill(ddl);
    await saveScriptAs(page, name);
    await expect(select).toHaveValue(name);
    await shot("script saved");

    await select.selectOption("");
    await expect(input).toHaveValue("");
    // Opening it puts the text back and runs nothing.
    await select.selectOption(name);
    await expect(input).toHaveValue(ddl);
    await expect(page.getByTestId("scripts-status")).toHaveCount(0);
    const probe = `SELECT * FROM ${table}`;
    await input.fill(probe);
    await page.getByTestId("scripts-run-all").click();
    await expect(page.getByTestId("scripts-status")).toContainText("Failed");

    // A reload shows the same script with its unsaved edit.
    await input.blur();
    await page.reload({ waitUntil: "networkidle" });
    await expect(select).toHaveValue(name);
    await expect(input).toHaveValue(probe);
    await expect(page.getByTestId("script-save")).toHaveText("Save");

    page.once("dialog", (d) => d.accept(renamed));
    await page.getByTestId("script-rename").click();
    await expect(select).toHaveValue(renamed);

    page.once("dialog", (d) => d.accept());
    await page.getByTestId("script-delete").click();
    await expect(select).toHaveValue("");
    await expect(input).toHaveValue(probe);
  } finally {
    await dropScript(baseURL, name);
    await dropScript(baseURL, renamed);
  }
});

// req: scripts, save, confirm
test("unsaved text is confirmed before a pick replaces it", async ({ duckPage: page, baseURL }) => {
  const name = scriptName();
  try {
    await openScriptsPage(page);
    const input = page.getByTestId("scripts-input");
    const select = page.getByTestId("script-select");
    await input.fill("SELECT 1");
    await saveScriptAs(page, name);
    await input.fill("SELECT 1, 2");

    page.once("dialog", (d) => d.dismiss());
    await select.selectOption("");
    await expect(input).toHaveValue("SELECT 1, 2");
    await expect(select).toHaveValue(name);

    page.once("dialog", (d) => d.accept());
    await select.selectOption("");
    await expect(input).toHaveValue("");
    await expect(select).toHaveValue("");
  } finally {
    await dropScript(baseURL, name);
  }
});

// req: scripts, save, name
test("saving the scratchpad under a taken name is refused", async ({ duckPage: page, baseURL, shot }) => {
  const name = scriptName();
  try {
    await openScriptsPage(page);
    const input = page.getByTestId("scripts-input");
    await input.fill("SELECT 1");
    await saveScriptAs(page, name);
    await page.getByTestId("script-select").selectOption("");
    await input.fill("SELECT 2");

    page.once("dialog", (d) => d.accept(name));
    await page.getByTestId("script-save").click();
    await expect(page.getByTestId("script-error")).toHaveText(`A script named “${name}” already exists.`);
    await shot("taken name refused");
    expect((await api(`${baseURL}/api/scripts/${name}`)).body.script).toBe("SELECT 1");
  } finally {
    await dropScript(baseURL, name);
  }
});

// req: scripts, save, waiting
test("the script list waits while a save is in flight", async ({ duckPage: page, baseURL }) => {
  const name = scriptName();
  try {
    await openScriptsPage(page);
    const select = page.getByTestId("script-select");
    await page.getByTestId("scripts-input").fill("SELECT 1");

    let release!: () => void;
    const held = new Promise<void>((r) => (release = r));
    await page.route("**/api/scripts", async (route) => {
      if (route.request().method() !== "POST") return route.continue();
      await held;
      await route.continue();
    });
    page.once("dialog", (d) => d.accept(name));
    await page.getByTestId("script-save").click();
    await expect(select).toBeDisabled();
    await expect(page.getByTestId("yaml-import")).toBeDisabled();

    release();
    await expect(page.getByTestId("script-save")).toHaveText("Saved");
    await expect(select).toBeEnabled();
    await expect(select).toHaveValue(name);
  } finally {
    await dropScript(baseURL, name);
  }
});

// req: scripts, save, gone
test("a script deleted elsewhere falls back to the scratchpad",async ({ duckPage: page, baseURL }) => {
  const name = scriptName();
  try {
    await openScriptsPage(page);
    const input = page.getByTestId("scripts-input");
    await input.fill("SELECT 1");
    await saveScriptAs(page, name);
    await input.fill("SELECT 1, 2");
    await input.blur();

    await dropScript(baseURL, name);
    await page.reload({ waitUntil: "networkidle" });
    await expect(page.getByTestId("script-select")).toHaveValue("");
    await expect(input).toHaveValue("SELECT 1, 2");
  } finally {
    await dropScript(baseURL, name);
  }
});

// req: scripts, save, gone
// req: scripts, save, load failure
for (const why of ["deleted elsewhere", "failing to load"]) {
  test(`picking a script ${why} keeps the text`, async ({ duckPage: page, baseURL, shot }) => {
    const deleted = why === "deleted elsewhere";
    const name = scriptName();
    try {
      await openScriptsPage(page);
      const input = page.getByTestId("scripts-input");
      const select = page.getByTestId("script-select");
      await input.fill("SELECT 1");
      await saveScriptAs(page, name);
      await select.selectOption("");
      await input.fill("SELECT 3");

      if (deleted) await dropScript(baseURL, name);
      else await page.route(`**/api/scripts/${name}?*`, (route) => route.fulfill({ status: 500, body: "boom" }));
      page.once("dialog", (d) => d.accept());
      await select.selectOption(name);
      const error = page.getByTestId("script-error");
      await expect(error).toBeVisible();
      if (deleted) await expect(error).toHaveText(`Script “${name}” no longer exists.`);
      await expect(input).toHaveValue("SELECT 3");
      await expect(select).toHaveValue("");
      // Only a deleted one leaves the list.
      await expect(select.locator(`option[value="${name}"]`)).toHaveCount(deleted ? 0 : 1);
      await shot(`script ${why} keeps the text`);
    } finally {
      await dropScript(baseURL, name);
    }
  });
}

// req: scripts, save, workspace
test("a workspace switch moves the text to the scratchpad", async ({ page, seeds, baseURL, shot }) => {
  const name = scriptName();
  const other = scriptName();
  const ws = `e2e-${uid(6)}`;
  await api(`${baseURL}/api/workspaces`, { json: { name: ws } });
  // The other workspace holds a script of the same name: the page must not adopt it.
  await api(`${baseURL}/api/scripts`, { json: { name, script: "SELECT 'theirs'", workspace: ws } });
  try {
    await connect(page, DUCK, await seeds.duckdb());
    await openScriptsPage(page);
    const input = page.getByTestId("scripts-input");
    const select = page.getByTestId("script-select");
    await input.fill("SELECT 'mine'");
    await saveScriptAs(page, name);
    await input.fill("SELECT 'edited'");
    await input.blur();

    await switchWorkspace(page, ws);
    await expect(select).toHaveValue("");
    await expect(input).toHaveValue("SELECT 'edited'");
    await shot("after workspace switch");
    await saveScriptAs(page, other);
    expect((await api(`${baseURL}/api/scripts/${name}?workspace=default`)).body.script).toBe("SELECT 'mine'");
    expect((await api(`${baseURL}/api/scripts/${name}?workspace=${ws}`)).body.script).toBe("SELECT 'theirs'");
    expect((await api(`${baseURL}/api/scripts/${other}?workspace=${ws}`)).body.script).toBe("SELECT 'edited'");
  } finally {
    const sid = await sessionId(page);
    if (sid) await api(`${baseURL}/api/sessions/${sid}`, { method: "PATCH", json: { workspace: "default" } });
    await dropScript(baseURL, name);
    for (const n of [name, other])
      await dropScript(baseURL, n, ws);
    await api(`${baseURL}/api/workspaces/${ws}`, { method: "DELETE", ok: false });
  }
});

// req: scripts, agent, scratchpad
// req: scripts, agent, unsaved
test("an agent push lands on the scratchpad", async ({ duckPage: page, baseURL, shot }) => {
  const name = scriptName();
  try {
    await openScriptsPage(page);
    const input = page.getByTestId("scripts-input");
    await input.fill("SELECT 1 AS saved");
    await saveScriptAs(page, name);
    await input.blur();

    const sid = await armRemote(page);
    await mcpCall(baseURL!, "push_script", { session_id: sid, script: "SELECT 42 AS answer", run: true });
    await expect(page.getByTestId("script-select")).toHaveValue("");
    await expect(page.getByTestId("scripts-output")).toContainText("42");
    await shot("agent push on the scratchpad");
    expect((await api(`${baseURL}/api/scripts/${name}`)).body.script).toBe("SELECT 1 AS saved");

    // Text typed on the scratchpad and left there gives way to the next push.
    await input.fill("SELECT 2 AS unsaved");
    await Promise.all([
      page.waitForResponse((r) => r.url().endsWith("/api/remote/lock") && r.request().postDataJSON().action === "release"),
      input.blur(),
    ]);
    const again = await mcpCall(baseURL!, "push_script", { session_id: sid, script: "SELECT 43 AS answer" });
    expect(again).toMatchObject({ ok: true });
    await expect(input).toHaveValue("SELECT 43 AS answer");
  } finally {
    await dropScript(baseURL, name);
  }
});

// req: gitsync, scripts, commit
test("a workspace in a repo commits its scripts", async ({ page, seeds, baseURL }) => {
  test.skip(!(await gitConfigured(baseURL!)), "the default workspace is not a git repo on this stack");
  const name = scriptName();
  const sql = "DELETE FROM staging_orders";
  try {
    await connect(page, DUCK, await seeds.duckdb());
    await openScriptsPage(page);
    await page.getByTestId("scripts-input").fill(sql);
    await saveScriptAs(page, name);
    await expect(page.getByTestId("script-save")).toHaveText("Saved");
    expect(await committedText(baseURL!, `scripts/${name}/script.sql`)).toBe(sql);
    page.once("dialog", (d) => d.accept());
    await page.getByTestId("script-delete").click();
    await expect(page.getByTestId("script-select")).toHaveValue("");
    expect(await committedText(baseURL!, `scripts/${name}/script.sql`)).toBeNull();
  } finally {
    await dropScript(baseURL, name);
  }
});

// req: export, script
test("a script exports and imports as YAML", async ({ duckPage: page, baseURL }, testInfo) => {
  const name = scriptName();
  const sql = "DELETE FROM staging_orders";
  try {
    await openScriptsPage(page);
    await page.getByTestId("scripts-input").fill(sql);
    await saveScriptAs(page, name);
    const [download] = await Promise.all([page.waitForEvent("download"), page.getByTestId("yaml-export").click()]);
    expect(download.suggestedFilename()).toBe(`${name}.script.yaml`);
    const saved = testInfo.outputPath(`${name}.script.yaml`);
    await download.saveAs(saved);
    expect(readFileSync(saved, "utf8")).toContain("kind: script");
    // Change and save the script, then import the export over it.
    await page.getByTestId("scripts-input").fill("SELECT 1");
    await page.getByTestId("script-save").click();
    await expect(page.getByTestId("script-save")).toHaveText("Saved");
    await page.getByTestId("yaml-import-file").setInputFiles(saved);
    await expect(page.getByTestId("yaml-import")).toHaveText("Imported");
    // The textbox keeps the newer text, so the page now differs from the store.
    await expect(page.getByTestId("script-save")).toHaveText("Save");
    expect((await api(`${baseURL}/api/scripts/${name}`)).body.script).toBe(sql);
  } finally {
    await dropScript(baseURL, name);
  }
});

for (const c of [DUCK, caseById("postgres")]) {
  // req: connect, read only, refused
  test(`a read-only connection refuses a script write [${c.id}]`, async ({ page, seeds, shot }) => {
    const seed = await seeds[c.seed]();
    const table = uniqueTable("qv_ro");
    try {
      await connect(page, c, seed, true);
      await openScriptsPage(page);
      const input = page.getByTestId("scripts-input");
      const status = page.getByTestId("scripts-status");

      // The read runs, the write is refused, and the script stops there.
      await input.fill(`SELECT 1 AS a; ${DDL[c.id].replace("{t}", table)}; SELECT 2 AS b`);
      await page.getByTestId("scripts-run-all").click();
      await expect(status).toHaveAttribute("data-ok", "false");
      await expect(status).toContainText("Statement #2 Failed - ");
      await shot(`${c.id} read-only write refused`);

      // Nothing was created, and a script that only reads still returns rows.
      await input.fill(`SELECT count(*) AS n FROM ${table}`);
      await page.getByTestId("scripts-run-all").click();
      await expect(status).toHaveAttribute("data-ok", "false");
      await input.fill("SELECT count(*) AS n FROM items");
      await page.getByTestId("scripts-run-all").click();
      await expect(status).toHaveAttribute("data-ok", "true");
      await expect(page.getByTestId("scripts-output").locator("tbody")).toContainText("3");
    } finally {
      await dropTable(c, seed, table);
    }
  });
}

// Fills the textbox and runs all of it.
async function runScript(page: Page, script: string): Promise<void> {
  await page.getByTestId("scripts-input").fill(script);
  await page.getByTestId("scripts-run-all").click();
}

// req: scripts, sql graph, shown
// req: scripts, sql graph, node
// req: scripts, sql graph, relationship
// req: scripts, sql graph, table
// req: scripts, sql graph, table alone
// req: scripts, sql graph, nested
// req: scripts, sql graph, lookup once
// req: scripts, sql graph, late
// req: graph, zoom, fit, legend
// req: graph, legend, width
test("a Postgres join is drawn as a graph when a view with one is picked", async ({ page, seeds, shot }) => {
  const db = await seeds.pgDb();
  const [staff, books] = [`qv_staff_of_every_branch_and_every_warehouse_${uid()}`, `qv_books_${uid()}`];
  await dbExec(
    "postgres",
    db,
    `CREATE TABLE ${staff} (id int PRIMARY KEY, name text, boss_id int CONSTRAINT boss REFERENCES ${staff}(id))`,
    `CREATE TABLE ${books} (id int PRIMARY KEY, title text, author_id int CONSTRAINT wrote REFERENCES ${staff}(id))`,
    `INSERT INTO ${staff} VALUES (1, 'Ada', NULL), (2, 'Ben', 1)`,
    `INSERT INTO ${books} VALUES (10, 'Tides', 2), (11, 'Salt', 2), (12, 'Orphan', NULL)`,
  );
  try {
    await connect(page, caseById("postgres"), db);
    await page.getByTestId("nav-scripts").click();
    const [graph, output] = [page.getByTestId("qv-graph"), page.getByTestId("scripts-output")];
    const [both, table] = [page.getByTestId("qv-view-both"), page.getByTestId("qv-view-table")];
    let lookups = 0;
    page.on("request", (r) => void (lookups += Number(r.url().endsWith("/api/db/script-graph"))));

    // Both columns named id, a computed one, and Orphan without an author.
    await runScript(
      page,
      `SELECT b.id, b.title, b.author_id, a.id, a.name, upper(a.name) AS loud FROM ${books} b LEFT JOIN ${staff} a ON a.id = b.author_id ORDER BY b.id`,
    );
    await expect(table).toHaveAttribute("aria-pressed", "true");
    await expect(output.locator("tbody tr")).toHaveCount(3);
    await expect(graph).toHaveCount(0);
    expect(lookups).toBe(0);
    await both.click();
    await expect(graph).toHaveAttribute("data-nodes", "4");
    await expect(graph).toHaveAttribute("data-edges", "2");
    await expect(output.locator("tbody tr")).toHaveCount(3);
    await expect(output).toContainText("BEN");
    await shot("postgres script: a join beside its graph");

    // Changing views asks nothing more.
    await table.click();
    await expect(graph).toHaveCount(0);
    await page.getByTestId("qv-view-graph").click();
    await expect(graph).toHaveAttribute("data-nodes", "4");
    await expect(output).toHaveCount(0);
    await both.click();
    expect(lookups).toBe(1);

    await expect(graph).toHaveAttribute("data-positions", /./);
    const at = JSON.parse((await graph.getAttribute("data-positions"))!);
    await graph.click({ position: at[`["${books}","10"]`] });
    const details = page.getByTestId("qv-details");
    await expect(details).toContainText(books);
    await expect(details).toContainText("Tides");
    await graph.click({ position: at[`["wrote",["${books}","10"],["${staff}","2"]]`] });
    await expect(details).toContainText("wrote");

    // The long table name is cut in the legend, whole on hover.
    const name = page.getByTestId("qv-graph-legend").getByTitle(staff);
    await expect(name).toHaveText(staff);
    expect(await name.evaluate((el) => el.scrollWidth > el.clientWidth)).toBe(true);
    const [wide, narrow] = [(await graph.boundingBox())!.width, (await page.getByTestId("qv-graph-legend").boundingBox())!.width];
    expect(narrow).toBeLessThanOrEqual(wide * 0.4 + 1);

    // No node is under the legend, as drawn and again after Fit.
    const clear = async () => {
      const [canvas, legend] = [(await graph.boundingBox())!, (await page.getByTestId("qv-graph-legend").boundingBox())!];
      const placed: Record<string, { x: number; y: number }> = JSON.parse((await graph.getAttribute("data-positions"))!);
      for (const [id, { x, y }] of Object.entries(placed))
        expect(canvas.x + x < legend.x || canvas.y + y > legend.y + legend.height, `${id} is under the legend`).toBe(true);
    };
    await clear();
    await page.getByTestId("qv-graph-fit").click();
    await clear();

    // A self-join through a CTE keeps its two sides apart.
    await runScript(page, `WITH s AS (SELECT * FROM ${staff}) SELECT e.*, b.id, b.name FROM s e JOIN s b ON b.id = e.boss_id`);
    await expect(table).toHaveAttribute("aria-pressed", "true");
    await both.click();
    await expect(graph).toHaveAttribute("data-nodes", "2");
    await expect(graph).toHaveAttribute("data-edges", "1");

    await runScript(page, `SELECT author_id, count(*) AS n FROM ${books} GROUP BY author_id`);
    await expect(output).toContainText("author_id");
    await both.click();
    await expect(page.getByTestId("scripts-no-graph")).toContainText("No graph: no table's whole primary key");
    await expect(output).toContainText("author_id");
    await expect(graph).toHaveCount(0);
    await shot("postgres script: no graph to draw");

    // The first result's answer arrives after the second's.
    let release = () => {};
    const held = new Promise<void>((done) => (release = done));
    await page.route("**/api/db/script-graph", async (route) => {
      if (route.request().postData()!.includes(staff)) await held;
      await route.continue();
    });
    await runScript(page, `SELECT id, name FROM ${staff}`);
    await expect(output).toContainText("Ada");
    await both.click();
    await expect(page.getByText("Looking for a graph…")).toBeVisible();
    await runScript(page, `SELECT id, title FROM ${books}`);
    await expect(output).toContainText("Tides");
    await both.click();
    await expect(graph).toHaveAttribute("data-nodes", "3");
    const late = page.waitForResponse((r) => r.url().endsWith("/api/db/script-graph"));
    release();
    await late;
    await expect(graph).toHaveAttribute("data-nodes", "3");
  } finally {
    await dbExec("postgres", db, `DROP TABLE IF EXISTS ${books}, ${staff}`);
  }
});

// req: scripts, sql graph, unsure
test("a Postgres script that may have read another schema's table draws no graph", async ({ page, seeds, shot }) => {
  const db = await seeds.pgDb();
  const [table, schema] = [`qv_twin_${uid()}`, `qv_other_${uid()}`];
  const columns = "(id int PRIMARY KEY, name text)";
  await dbExec("postgres", db, `CREATE TABLE ${table} ${columns}`, `INSERT INTO ${table} VALUES (1, 'ours')`);
  try {
    await connect(page, caseById("postgres"), db);
    await page.getByTestId("nav-scripts").click();
    const [graph, output] = [page.getByTestId("qv-graph"), page.getByTestId("scripts-output")];
    const [both, none] = [page.getByTestId("qv-view-both"), page.getByTestId("scripts-no-graph")];

    // Statements that leave the name one meaning do not matter.
    await runScript(page, `UPDATE ${table} SET name = 'still ours'; SELECT * FROM ${table}`);
    await expect(output).toContainText("still ours");
    await both.click();
    await expect(graph).toHaveAttribute("data-nodes", "1");

    await runScript(
      page,
      `CREATE SCHEMA ${schema}; CREATE TABLE ${schema}.${table} ${columns}; INSERT INTO ${schema}.${table} VALUES (7, 'theirs'); SET search_path = ${schema}; SELECT * FROM ${table}`,
    );
    await expect(output).toContainText("theirs");
    await both.click();
    await expect(none).toContainText(`several schemas have ${table}`);
    await expect(graph).toHaveCount(0);
    await shot("postgres script: a name several schemas have");

    // On its own it reads the login's own schema, as the lookup does.
    await runScript(page, `SELECT * FROM ${table}`);
    await expect(output).toContainText("still ours");
    await both.click();
    await expect(graph).toHaveAttribute("data-nodes", "1");
  } finally {
    await dbExec("postgres", db, `DROP SCHEMA IF EXISTS ${schema} CASCADE`, `DROP TABLE IF EXISTS ${table}`);
  }
});

// The status line of an INSERT of 3 rows: each driver's own word for it.
const INSERT_STATUS: Record<string, string> = {
  clickhouse: "2 statements · OK · ",
  postgres: "2 statements · INSERT 0 3 · ",
  mysql: "2 statements · OK, 3 rows affected · ",
  duckdb: "2 statements · OK · ",
  sqlite: "2 statements · OK · ",
};
for (const c of CASES) {
  // req: scripts, rows, status
  // req: scripts, rows, last
  test(`a write last shows the driver's status and no table [${c.id}]`, async ({ page, seeds }) => {
    const seed = await seeds[c.seed]();
    const table = uniqueTable("qv_status");
    try {
      await connect(page, c, seed);
      await openScriptsPage(page);
      await runScript(page, `${DDL[c.id].replace("{t}", table)}; INSERT INTO ${table} VALUES (1, 'a'), (2, 'b'), (3, 'c')`);
      await expect(page.getByTestId("scripts-status")).toContainText(INSERT_STATUS[c.id]);
      await expect(page.getByTestId("scripts-output")).toHaveCount(0);
    } finally {
      await dropTable(c, seed, table);
    }
  });

  // req: scripts, run, next run
  test(`a temporary table is gone in the next run [${c.id}]`, async ({ page, seeds }) => {
    await connect(page, c, await seeds[c.seed]());
    await openScriptsPage(page);
    const table = uniqueTable("qv_tmp");
    const status = page.getByTestId("scripts-status");
    await runScript(page, TEMP_DDL[c.id].replace("{t}", table));
    await expect(status).toHaveAttribute("data-ok", "true");
    await runScript(page, `SELECT x FROM ${table}`);
    await expect(status).toContainText("Statement #1 Failed - ");
  });
}

for (const c of ["postgres", "mysql", "duckdb", "sqlite"].map(caseById)) {
  // req: scripts, run, transaction
  test(`a failed script in a transaction applies nothing [${c.id}]`, async ({ page, seeds }) => {
    const seed = await seeds[c.seed]();
    const table = uniqueTable("qv_tx");
    try {
      await connect(page, c, seed);
      await openScriptsPage(page);
      const status = page.getByTestId("scripts-status");
      await runScript(page, DDL[c.id].replace("{t}", table));
      await expect(status).toHaveAttribute("data-ok", "true");
      await runScript(page, `BEGIN; INSERT INTO ${table} VALUES (1, 'a'); SELECT * FROM no_such_table; COMMIT`);
      await expect(status).toContainText("Statement #3 Failed - ");
      await runScript(page, `SELECT count(*) AS n FROM ${table}`);
      await expect(page.getByTestId("scripts-output").locator("tbody")).toHaveText("0");
    } finally {
      await dropTable(c, seed, table);
    }
  });
}

// req: scripts, statements, blank
// req: scripts, statements, unterminated
test("blank statements are dropped and an open quote keeps the rest", async ({ duckPage: page }) => {
  await openScriptsPage(page);
  const status = page.getByTestId("scripts-status");
  await runScript(page, "SELECT 1 AS a; ;\n;SELECT 'x;y' AS b; ");
  await expect(status).toContainText("2 statements · 1 row");
  await runScript(page, "SELECT 1 AS a; SELECT 'open; SELECT 3 AS c");
  await expect(status).toContainText("Statement #2 Failed - ");
  await expect(status).toContainText("unterminated string literal");
  await expect(page.getByTestId("scripts-failed-mark")).toHaveText("SELECT 'open; SELECT 3 AS c");
});

// req: scripts, clickhouse, format
test("clickhouse output in its own FORMAT is text in the status line", async ({ page, seeds }) => {
  await connect(page, CH, await seeds.testDb());
  await openScriptsPage(page);
  await runScript(page, "SELECT 1, 'a' FORMAT CSV");
  await expect(page.getByTestId("scripts-status")).toContainText('1,"a"');
  await expect(page.getByTestId("scripts-output")).toHaveCount(0);
});

// req: scripts, files, memory
test("a :memory: database is new on every run", async ({ page }) => {
  await connect(page, DUCK, ":memory:");
  await openScriptsPage(page);
  await runScript(page, "CREATE TABLE t (id INTEGER); INSERT INTO t VALUES (1); SELECT id FROM t");
  await expect(page.getByTestId("scripts-status")).toContainText("3 statements · 1 row");
  await runScript(page, "SELECT id FROM t");
  await expect(page.getByTestId("scripts-status")).toContainText("Statement #1 Failed - ");
});

// req: scripts, files, sqlite
test("sqlite keeps each statement as it runs, and a script's own transaction", async ({ page, seeds }) => {
  const sqlite = caseById("sqlite");
  const seed = await seeds.sqlite();
  const table = uniqueTable("qv_auto");
  try {
    await connect(page, sqlite, seed);
    await openScriptsPage(page);
    const status = page.getByTestId("scripts-status");
    await runScript(page, `CREATE TABLE ${table} (id INTEGER); INSERT INTO ${table} VALUES (1); SELECT * FROM no_such_table`);
    await expect(status).toContainText("Statement #3 Failed - ");
    await runScript(page, `BEGIN; INSERT INTO ${table} VALUES (2); COMMIT; SELECT id FROM ${table}`);
    await expect(status).toContainText("4 statements · 2 rows");
  } finally {
    await dropTable(sqlite, seed, table);
  }
});

// req: scripts, files, no reach
// req: scripts, files, folder
test("a duckdb script writes other files on a folder, not on a file", async ({ page, seeds }, testInfo) => {
  const status = page.getByTestId("scripts-status");
  const refused = testInfo.outputPath("refused.csv");
  await connect(page, DUCK, await seeds.duckdb());
  await openScriptsPage(page);
  await runScript(page, `COPY (SELECT 1 AS a) TO '${refused}'`);
  await expect(status).toContainText("Statement #1 Failed - ");
  expect(existsSync(refused)).toBe(false);

  const folder = testInfo.outputPath("exports");
  mkdirSync(folder);
  const written = testInfo.outputPath("written.csv");
  await connect(page, DUCK, folder);
  await openScriptsPage(page);
  await runScript(page, `COPY (SELECT 1 AS a) TO '${written}'`);
  await expect(status).toHaveAttribute("data-ok", "true");
  expect(existsSync(written)).toBe(true);
});

// req: scripts, files, no reach, locked
test("a duckdb script cannot turn external file access back on", async ({ duckPage: page }) => {
  await openScriptsPage(page);
  await runScript(page, "SET enable_external_access = true; SELECT 1 AS a");
  await expect(page.getByTestId("scripts-status")).toContainText("Statement #1 Failed - ");
  await expect(page.getByTestId("scripts-status")).toContainText("external access");
});

// req: scripts, files, attach
test("a sqlite script writes a file it attaches", async ({ page, seeds }, testInfo) => {
  const attached = testInfo.outputPath("attached.db");
  const own = testInfo.outputPath("own.db"); // a file in AGENT_FILE_PATHS, as the seeds are, refuses ATTACH
  copyFileSync(await seeds.sqlite(), own);
  await connect(page, caseById("sqlite"), own);
  await openScriptsPage(page);
  await runScript(page, `ATTACH '${attached}' AS x; CREATE TABLE x.t (id INTEGER)`);
  await expect(page.getByTestId("scripts-status")).toContainText("2 statements · OK");
  expect(existsSync(attached)).toBe(true);
});

// req: scripts, session, database
test("switching database clears the results and keeps the text", async ({ page, seeds }) => {
  await connect(page, CH, await seeds.testDb());
  await openScriptsPage(page);
  await runScript(page, "SELECT currentDatabase() AS db");
  await expect(page.getByTestId("scripts-output")).toBeVisible();

  await page.getByTestId("connection-status").click();
  await page.getByTestId("db-select-filter").fill("system");
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("connection-status")).toContainText("· system");
  await expect(page.getByTestId("scripts-status")).toHaveCount(0);
  await expect(page.getByTestId("scripts-output")).toHaveCount(0);
  await expect(page.getByTestId("scripts-input")).toHaveValue("SELECT currentDatabase() AS db");
});
