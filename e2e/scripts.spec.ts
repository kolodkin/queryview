// The Scripts page (`/scripts`): a flat SQL textbox that runs a `;`-separated
// script as written — writes included — leaving one status line and, when the
// last statement returned rows, a results table, for every driver (same seeds
// as drivers.spec.ts); and the header that saves scripts by name.
import { readFileSync } from "node:fs";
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
  remoteText,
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
  // req: user_guide/scripts/run-all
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

  // req: user_guide/scripts/one-connection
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

// req: user_guide/scripts/row-cap
test("clickhouse row cap leaves subqueries alone", async ({ page, seeds }) => {
  // The cap is a setting on the ClickHouse session; it must bound only the
  // statement's own result, never what a subquery feeds it.
  await connect(page, CH, await seeds.testDb());
  await openScriptsPage(page);

  await page.getByTestId("scripts-input").fill("SELECT count() AS n FROM (SELECT number FROM numbers(200000))");
  await page.getByTestId("scripts-run-all").click();
  await expect(page.getByTestId("scripts-output")).toContainText("200000");
});

// req: user_guide/scripts/error-stops
test("run all stops at the first failing statement", async ({ page, seeds, shot }) => {
  await connect(page, DUCK, await seeds.duckdb());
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

// req: user_guide/scripts/run-current
test("run current runs the statement under the cursor", async ({ page, seeds }) => {
  await connect(page, DUCK, await seeds.duckdb());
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

// req: user_guide/scripts/session-text
test("sql text is remembered and results are not", async ({ page, seeds }) => {
  await connect(page, DUCK, await seeds.duckdb());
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

// req: user_guide/scripts/textarea-sizes
test("textarea sizes collapse and expand", async ({ page, seeds, shot }) => {
  // Min collapses the textbox so the results get the room; the other steps
  // set its height in rows. The text survives every step.
  await connect(page, DUCK, await seeds.duckdb());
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

// req: user_guide/scripts/mysql-script, user_guide/scripts/statements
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

// req: user_guide/scripts/server-files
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

// req: user_guide/scripts/saved-scripts
test("a script saves, reopens without running, renames and deletes", async ({ page, seeds, baseURL, shot }) => {
  const name = scriptName();
  const renamed = scriptName();
  const table = `t_${uid()}`;
  const ddl = `CREATE TABLE ${table} (id INTEGER)`;
  try {
    await connect(page, DUCK, await seeds.duckdb());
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

// req: user_guide/scripts/saved-scripts
test("unsaved text is confirmed before a pick replaces it", async ({ page, seeds, baseURL }) => {
  const name = scriptName();
  try {
    await connect(page, DUCK, await seeds.duckdb());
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

// req: user_guide/scripts/saved-scripts
test("saving the scratchpad under a taken name is refused", async ({ page, seeds, baseURL, shot }) => {
  const name = scriptName();
  try {
    await connect(page, DUCK, await seeds.duckdb());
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

// req: user_guide/scripts/saved-scripts
test("the script list waits while a save is in flight", async ({ page, seeds, baseURL }) => {
  const name = scriptName();
  try {
    await connect(page, DUCK, await seeds.duckdb());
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

// req: user_guide/scripts/saved-scripts
test("a script deleted elsewhere falls back to the scratchpad",async ({ page, seeds, baseURL }) => {
  const name = scriptName();
  try {
    await connect(page, DUCK, await seeds.duckdb());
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

// req: user_guide/scripts/saved-scripts
test("picking a script deleted elsewhere keeps the text", async ({ page, seeds, baseURL, shot }) => {
  const name = scriptName();
  try {
    await connect(page, DUCK, await seeds.duckdb());
    await openScriptsPage(page);
    const input = page.getByTestId("scripts-input");
    const select = page.getByTestId("script-select");
    await input.fill("SELECT 1");
    await saveScriptAs(page, name);
    await select.selectOption("");
    await input.fill("SELECT 3");

    await dropScript(baseURL, name);
    page.once("dialog", (d) => d.accept());
    await select.selectOption(name);
    await expect(page.getByTestId("script-error")).toHaveText(`Script “${name}” no longer exists.`);
    await expect(input).toHaveValue("SELECT 3");
    await expect(select).toHaveValue("");
    await expect(select.locator(`option[value="${name}"]`)).toHaveCount(0);
    await shot("deleted script keeps the text");
  } finally {
    await dropScript(baseURL, name);
  }
});

// req: user_guide/scripts/saved-scripts
test("a script that fails to load leaves the page as it is", async ({ page, seeds, baseURL }) => {
  const name = scriptName();
  try {
    await connect(page, DUCK, await seeds.duckdb());
    await openScriptsPage(page);
    const input = page.getByTestId("scripts-input");
    const select = page.getByTestId("script-select");
    await input.fill("SELECT 1");
    await saveScriptAs(page, name);
    await select.selectOption("");
    await input.fill("SELECT 3");

    await page.route(`**/api/scripts/${name}?*`, (route) => route.fulfill({ status: 500, body: "boom" }));
    page.once("dialog", (d) => d.accept());
    await select.selectOption(name);
    await expect(page.getByTestId("script-error")).toBeVisible();
    await expect(input).toHaveValue("SELECT 3");
    await expect(select).toHaveValue("");
  } finally {
    await dropScript(baseURL, name);
  }
});

// req: user_guide/scripts/saved-scripts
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

// req: user_guide/scripts/saved-scripts
test("an agent push lands on the scratchpad", async ({ page, seeds, baseURL, shot }) => {
  const name = scriptName();
  try {
    await connect(page, DUCK, await seeds.duckdb());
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
  } finally {
    await dropScript(baseURL, name);
  }
});

// req: user_guide/gitsync/scripts-in-git
test("a synced workspace commits its scripts", async ({ page, seeds, baseURL }) => {
  test.skip(!(await gitConfigured(baseURL!)), "git sync is not configured for this stack");
  const name = scriptName();
  const sql = "DELETE FROM staging_orders";
  try {
    await connect(page, DUCK, await seeds.duckdb());
    await openScriptsPage(page);
    await page.getByTestId("scripts-input").fill(sql);
    await saveScriptAs(page, name);
    await expect(page.getByTestId("script-save")).toHaveText("Saved");
    expect(await remoteText(baseURL!, `scripts/${name}/script.sql`)).toBe(sql);
    page.once("dialog", (d) => d.accept());
    await page.getByTestId("script-delete").click();
    await expect(page.getByTestId("script-select")).toHaveValue("");
    expect(await remoteText(baseURL!, `scripts/${name}/script.sql`)).toBeNull();
  } finally {
    await dropScript(baseURL, name);
  }
});

// req: user_guide/export_import/script-yaml
test("a script exports and imports as YAML", async ({ page, seeds, baseURL }, testInfo) => {
  const name = scriptName();
  const sql = "DELETE FROM staging_orders";
  try {
    await connect(page, DUCK, await seeds.duckdb());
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
  // req: user_guide/connect/read-only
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
