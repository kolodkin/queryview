// The Hooks page (docs/user_guide/hooks.md): scripts that set a workspace
// parameter on a schedule. The schedule ticks every 5 s, inside expect's 15 s.
import type { Page } from "@playwright/test";

import { DUCK, api, connect, expect, openDashboard, test, uid } from "./fixtures";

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
  html: `<qv-param name="workspace.${name}"></qv-param>`,
  queries: {},
  params: [{ name: `workspace.${name}`, kind: "text", readonly: true }],
});

// req: user_guide/hooks/hook-failure
test("a failing hook says why and keeps the value", async ({ page, seeds, baseURL }) => {
  const name = `e2e_${uid(6)}`;
  await writeHook(page, name, OK);
  await expect(page.getByTestId("hook-last-run")).toContainText("alpha,beta");
  try {
    await page.getByTestId("hook-script").fill(BAD);
    await page.getByTestId("hook-save").click();
    await expect(page.getByTestId("hook-last-run")).toContainText("ValueError: bad feed");
    await connect(page, DUCK, await seeds.duckdb());
    const frame = await openDashboard(page, baseURL, dash(name));
    await expect(frame.getByTestId("qv-param")).toHaveValue("alpha,beta");
    await expect(frame.getByTestId("param-hook-error")).toHaveText("ValueError: bad feed");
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

// req: user_guide/hooks/write-hook
test("a bad interval is refused before saving", async ({ page }) => {
  await openHooks(page);
  await page.getByTestId("hook-every").fill("30");
  await expect(page.getByTestId("hook-save")).toBeDisabled();
  await page.getByTestId("hook-every").fill("90");
  await expect(page.getByTestId("hook-save")).toBeEnabled();
});
