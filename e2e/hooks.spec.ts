// The Hooks page (docs/user_guide/hooks.md): scripts that set a workspace
// parameter on a schedule. The schedule ticks every 5 s, inside expect's 15 s.
import { execFile } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { promisify } from "node:util";
import type { Page } from "@playwright/test";

import { DUCK, api, armRemote, connect, expect, gitConfigured, mcpCall, openDashboard, test, uid } from "./fixtures";

const OK = 'async def hook():\n    return "alpha,beta"\n';
const BAD = 'async def hook():\n    raise ValueError("bad feed")\n';

async function openHooks(page: Page): Promise<void> {
  await page.goto("/hooks");
  await expect(page.getByTestId("hooks-view")).toBeVisible();
}

/** Write a new hook on the page, check Run now, and save it as `name`. */
async function writeHook(page: Page, name: string, script: string): Promise<void> {
  await openHooks(page);
  await page.getByTestId("hook-select").selectOption("");
  await page.getByTestId("hook-script").fill(script);
  await page.getByTestId("hook-every").fill("60");
  page.once("dialog", (d) => d.accept(name));
  await page.getByTestId("hook-save").click();
  await expect(page.getByTestId("hook-select")).toHaveValue(name);
  await expect(page.getByTestId("hook-save")).toHaveText("Saved");
}

async function dropHook(baseURL: string | undefined, name: string): Promise<void> {
  await api(`${baseURL}/api/hooks/${name}`, { method: "DELETE", ok: false });
}

const dash = (name: string) => ({
  name: `hooked ${name}`,
  html: `<body style="background:#0f172a;color:#e2e8f0;font-family:sans-serif;padding:1rem">
<h2>Watchlist</h2>
<qv-param name="workspace.${name}"></qv-param>
</body>`,
  queries: {},
  params: [{ name: `workspace.${name}`, kind: "text", readonly: true }],
});

// req: user_guide/hooks/hook-failure
test("a failing hook says why and keeps the value", async ({ page, seeds, baseURL, shot }) => {
  const name = `e2e_${uid(6)}`;
  await writeHook(page, name, OK);
  await expect(page.getByTestId("hook-last-run")).toContainText("alpha,beta");
  await shot("saved hook with its last run");
  try {
    await page.getByTestId("hook-script").fill(BAD);
    await page.getByTestId("hook-save").click();
    await expect(page.getByTestId("hook-last-run")).toContainText("ValueError: bad feed");
    await shot("failed run shows its error");
    await connect(page, DUCK, await seeds.duckdb());
    const frame = await openDashboard(page, baseURL, dash(name));
    await expect(frame.getByTestId("qv-param")).toHaveValue("alpha,beta");
    // The value is stale: when it was stored, and the error for its author.
    const stale = frame.getByTestId("param-hook-error");
    await expect(stale).toHaveText("⚠ Last updated just now; its hook is failing");
    await expect(stale).toHaveAttribute("title", "ValueError: bad feed");
    await shot("dashboard keeps the value and shows the hook error");
  } finally {
    await dropHook(baseURL, name);
  }
});

// req: user_guide/hooks/rename-delete
test("rename and delete", async ({ page, baseURL }) => {
  const name = `e2e_${uid(6)}`;
  const renamed = `${name}_2`;
  await writeHook(page, name, OK);
  try {
    page.once("dialog", (d) => d.accept(renamed));
    await page.getByTestId("hook-rename").click();
    const select = page.getByTestId("hook-select");
    await expect(select).toHaveValue(renamed);
    await expect(select.locator(`option[value="${name}"]`)).toHaveCount(0);
    page.once("dialog", (d) => d.accept());
    await page.getByTestId("hook-delete").click();
    await expect(select).toHaveValue("");
    await expect(select.locator(`option[value="${renamed}"]`)).toHaveCount(0);
  } finally {
    await dropHook(baseURL, name);
    await dropHook(baseURL, renamed);
  }
});

// req: user_guide/hooks/hook-url
test("the hook shown is in the URL", async ({ page, baseURL }) => {
  const name = `e2e_${uid(6)}`;
  await writeHook(page, name, OK);
  try {
    await expect(page).toHaveURL(new RegExp(`/hooks\\?name=${name}$`));
    await page.getByTestId("hook-select").selectOption("");
    await expect(page).toHaveURL(/\/hooks$/);
    await page.goto(`/hooks?name=${name}`);
    await expect(page.getByTestId("hook-select")).toHaveValue(name);
    await expect(page.getByTestId("hook-script")).toHaveValue(OK);
  } finally {
    await dropHook(baseURL, name);
  }
});

// req: user_guide/hooks/write-hook
test("a bad interval is refused before saving", async ({ page }) => {
  await openHooks(page);
  await page.getByTestId("hook-every").fill("30");
  await expect(page.getByTestId("hook-save")).toBeDisabled();
  await page.getByTestId("hook-every").fill("90");
  await expect(page.getByTestId("hook-save")).toBeEnabled();
});

// req: user_guide/hooks/write-hook
test("Run now shows a value's lines as lines", async ({ page }) => {
  await openHooks(page);
  await page.getByTestId("hook-script").fill('async def hook():\n    return "alpha\\nbeta"\n');
  await page.getByTestId("hook-run").click();
  const result = page.getByTestId("hook-run-result");
  await expect(result).toHaveAttribute("data-ok", "true");
  // innerText follows the CSS: a collapsed line break reads as a space.
  expect(await result.innerText()).toBe("alpha\nbeta");
});

// req: user_guide/hooks/agent-push
test("an agent's push lands on the page as a draft", async ({ page, seeds, baseURL, shot }) => {
  const name = `e2e_${uid(6)}`;
  // The agent toggle shows once a connection is open.
  await connect(page, DUCK, await seeds.duckdb());
  const sid = await armRemote(page);
  const pushed = await mcpCall(baseURL!, "push_hook", { session_id: sid, script: OK, every: 120 });
  expect(pushed.ok).toBeTruthy();
  await expect(page).toHaveURL(/\/hooks$/);
  await expect(page.getByTestId("hook-script")).toHaveValue(OK);
  await expect(page.getByTestId("hook-every")).toHaveValue("120");
  await expect(page.getByTestId("hook-select")).toHaveValue("");
  await shot("agent draft on the hooks page");
  page.once("dialog", (d) => d.accept(name));
  await page.getByTestId("hook-save").click();
  await expect(page.getByTestId("hook-save")).toHaveText("Saved");
  try {
    await page.getByTestId("hook-select").selectOption("");
    expect((await mcpCall(baseURL!, "push_hook", { session_id: sid, name, every: 300 })).ok).toBeTruthy();
    await expect(page.getByTestId("hook-select")).toHaveValue(name);
    await expect(page.getByTestId("hook-every")).toHaveValue("300");
    await expect(page.getByTestId("hook-script")).toHaveValue(OK);
    await expect(page.getByTestId("hook-save")).toHaveText("Save");
  } finally {
    await dropHook(baseURL, name);
  }
});

/** The text of `path` on the default workspace's git branch, or null without it. */
async function remoteText(baseURL: string, path: string): Promise<string | null> {
  const { workspaces } = (await api(`${baseURL}/api/workspaces`)).body as { workspaces: { name: string; branch: string }[] };
  const branch = workspaces.find((w) => w.name === "default")!.branch;
  const dir = mkdtempSync(join(tmpdir(), "qv-hooks-"));
  try {
    await promisify(execFile)("git", ["clone", "-q", "--depth", "1", "--branch", branch, process.env.E2E_GIT_REMOTE!, dir]);
    return readFileSync(join(dir, path), "utf8");
  } catch {
    return null;
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

// req: user_guide/gitsync/hooks-in-git
test("a synced workspace commits its hooks", async ({ page, baseURL }) => {
  test.skip(!(await gitConfigured(baseURL!)), "git sync is not configured for this stack");
  const name = `e2e_${uid(6)}`;
  await writeHook(page, name, OK);
  try {
    expect(await remoteText(baseURL!, `hooks/${name}/hook.py`)).toBe(OK);
    expect(await remoteText(baseURL!, `hooks/${name}/meta.yaml`)).toContain("every: 60");
    page.once("dialog", (d) => d.accept());
    await page.getByTestId("hook-delete").click();
    await expect(page.getByTestId("hook-select")).toHaveValue("");
    expect(await remoteText(baseURL!, `hooks/${name}/hook.py`)).toBeNull();
  } finally {
    await dropHook(baseURL, name);
  }
});

// req: user_guide/export-import/hook-yaml
test("a hook exports and imports as YAML", async ({ page, baseURL, shot }, testInfo) => {
  const name = `e2e_${uid(6)}`;
  await writeHook(page, name, OK);
  try {
    const [download] = await Promise.all([page.waitForEvent("download"), page.getByTestId("yaml-export").click()]);
    expect(download.suggestedFilename()).toBe(`${name}.hook.yaml`);
    const saved = testInfo.outputPath(`${name}.hook.yaml`);
    await download.saveAs(saved);
    expect(readFileSync(saved, "utf8")).toContain("kind: hook");
    // Drift the saved hook, then import the export over it.
    await page.getByTestId("hook-every").fill("300");
    await page.getByTestId("hook-save").click();
    await expect(page.getByTestId("hook-save")).toHaveText("Saved");
    await page.getByTestId("yaml-import-file").setInputFiles(saved);
    await expect(page.getByTestId("yaml-import")).toHaveText("Imported");
    await expect(page.getByTestId("hook-every")).toHaveValue("60");
    await expect(page.getByTestId("hook-script")).toHaveValue(OK);
    await shot("imported yaml restored the hook");
  } finally {
    await dropHook(baseURL, name);
  }
});
