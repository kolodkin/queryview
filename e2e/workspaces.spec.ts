// Workspaces, their folders, git sync and popovers: none needs a database. The
// YAML and restore round trips are in acceptance.spec.ts.
import { execFileSync } from "node:child_process";
import { readFileSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import type { Page } from "@playwright/test";
import { api, expect, sessionId, switchWorkspace, tempRepo, test, uid } from "./fixtures";

// req: workspace, switch, own dashboards
test("switcher isolates dashboards", async ({ page, baseURL }) => {
  // Uses a uniquely-named workspace and cleans it up so reruns are idempotent.
  const ws = `e2e-${uid(6)}`;
  const dash = `ws dash ${ws}`;
  await api(`${baseURL}/api/workspaces`, { json: { name: ws } });
  await api(`${baseURL}/api/dashboards`, {
    json: { name: dash, connection: "prod", html: "<html><body>ws</body></html>", queries: {}, workspace: ws },
  });

  try {
    // Default workspace: the dashboard is absent from its list.
    await page.goto("/dashboard");
    await expect(page.getByTestId("workspace-switcher")).toContainText("default");
    const { body } = await api(`${baseURL}/api/dashboards`);
    expect(body.dashboards.map((d: { name: string }) => d.name)).not.toContain(dash);

    // Switch: the page views remount and the dashboard resolves in that workspace.
    await switchWorkspace(page, ws);
    await page.goto(`/dashboard?name=${encodeURIComponent(dash)}`);
    await expect(page.locator("body")).not.toContainText("not found");
  } finally {
    // Reset this session's workspace. Workspace deletion is best-effort (it
    // still owns the dashboard, so the API returns 409 — there is no
    // dashboard-delete endpoint yet; see docs/future.md).
    const sid = await sessionId(page);
    if (sid) await api(`${baseURL}/api/sessions/${sid}`, { method: "PATCH", json: { workspace: "default" } });
    await api(`${baseURL}/api/workspaces/${ws}`, { method: "DELETE", ok: false });
  }
});

// req: workspace, switch, own dashboards
// req: workspace, switch, reload
// req: workspace, default, exists
test("switching lists that workspace's dashboards only", async ({ page, baseURL }) => {
  const ws = `e2e-${uid(6)}`;
  const save = (name: string, workspace: string) =>
    api(`${baseURL}/api/dashboards`, { json: { name, html: "<p/>", queries: {}, workspace } });
  const [shared, mine] = [`shared ${ws}`, `mine ${ws}`];
  await api(`${baseURL}/api/workspaces`, { json: { name: ws } });
  await save(shared, "default");
  await save(shared, ws);
  await save(mine, ws);
  try {
    await page.goto("/dashboard");
    await expect(page.getByTestId("workspace-switcher")).toContainText("default");
    const option = (name: string) => page.getByTestId("dashboard-select").locator("option", { hasText: name });
    await expect(option(shared)).toHaveCount(1);
    await expect(option(mine)).toHaveCount(0);
    await switchWorkspace(page, ws);
    await expect(option(mine)).toHaveCount(1);
    await expect(option(shared)).toHaveCount(1);
    await switchWorkspace(page, "default");
    await expect(option(mine)).toHaveCount(0);
  } finally {
    for (const [name, w] of [[shared, "default"], [shared, ws], [mine, ws]])
      await api(`${baseURL}/api/dashboards/${encodeURIComponent(name)}?workspace=${w}`, { method: "DELETE", ok: false });
    await api(`${baseURL}/api/workspaces/${ws}`, { method: "DELETE", ok: false });
  }
});

// req: workspace, manage, create
// req: workspace, manage, rename
// req: workspace, manage, taken
// req: workspace, manage, token
// req: workspace, delete, empty
// req: workspace, delete, not empty
test("the manage panel creates, renames and deletes a workspace", async ({ page, baseURL }) => {
  const [first, renamed] = [`e2e-${uid(6)}`, `e2e-${uid(6)}`];
  const switcher = page.getByTestId("workspace-switcher");
  const name = page.getByTestId("workspace-name-input");
  const manage = async () => {
    await switcher.click();
    await page.getByTestId("workspace-manage").click();
  };
  page.on("dialog", (d) => d.accept());
  await page.goto("/dashboard");
  try {
    await manage();
    await name.fill("default");
    await page.getByTestId("workspace-create").click();
    await expect(page.getByTestId("workspace-error")).toContainText("already exists");
    await name.fill(first);
    await page.getByTestId("workspace-create").click();
    await expect(switcher).toContainText(first);

    await manage();
    await name.fill(renamed);
    await page.getByTestId("workspace-save").click();
    await expect(switcher).toContainText(renamed);

    // Nothing listens there: the settings are saved, the sync is not.
    await manage();
    const remote = page.getByTestId("workspace-remote-input");
    await remote.fill("http://user:s3cret@127.0.0.1:9/repo.git");
    await page.getByTestId("workspace-save").click();
    await expect(page.getByTestId("workspace-error")).toContainText("Saved, but syncing with the repo failed");
    await page.reload();
    await manage();
    await expect(remote).toHaveAttribute("placeholder", "http://127.0.0.1:9/repo.git");
    await api(`${baseURL}/api/workspaces/${renamed}`, { method: "PATCH", json: { remote: null } });

    const held = { name: "held", html: "<p/>", queries: {}, workspace: renamed };
    await api(`${baseURL}/api/dashboards`, { json: held });
    await page.getByTestId("workspace-delete").click();
    await expect(page.getByTestId("workspace-error")).toContainText("still contains 1 entities");
    await api(`${baseURL}/api/dashboards/held?workspace=${renamed}`, { method: "DELETE" });
    await page.getByTestId("workspace-delete").click();
    await expect(switcher).toContainText("default");
  } finally {
    for (const w of [first, renamed]) await api(`${baseURL}/api/workspaces/${w}`, { method: "DELETE", ok: false });
  }
});

const dropWorkspace = async (baseURL: string | undefined, ws: string, items: string[] = []) => {
  for (const item of items) await api(`${baseURL}/api/${item}?workspace=${ws}`, { method: "DELETE", ok: false });
  await api(`${baseURL}/api/workspaces/${ws}`, { method: "DELETE", ok: false });
};

async function openManage(page: Page): Promise<void> {
  await page.getByTestId("workspace-switcher").click();
  await page.getByTestId("workspace-manage").click();
}

// req: gitsync, remote, none
// req: gitsync, repo
test("a workspace in a plain folder offers no Sync and no Restore", async ({ page, baseURL }) => {
  const [ws, dash] = [`e2e-${uid(6)}`, `plain ${uid(6)}`];
  await api(`${baseURL}/api/workspaces`, { json: { name: ws } });
  try {
    const saved = await api(`${baseURL}/api/dashboards`, { json: { name: dash, html: "<p>x</p>", queries: {}, workspace: ws } });
    expect(saved.body.committed).toBe(false);
    await page.goto("/dashboard");
    await switchWorkspace(page, ws);
    await expect(page.getByTestId("dashboard-select").locator("option", { hasText: dash })).toHaveText(dash);
    await expect(page.getByTestId("git-restore-toggle")).toHaveCount(0);
    await openManage(page);
    await expect(page.getByTestId("ws-folder")).toBeVisible();
    await expect(page.getByTestId("workspace-sync")).toHaveCount(0);
  } finally {
    await dropWorkspace(baseURL, ws, [`dashboards/${encodeURIComponent(dash)}`]);
  }
});

// req: workspace, folder
// req: gitsync, restore, list
test("a workspace on a local path keeps and commits its items in that folder", async ({ page, baseURL }) => {
  const [ws, dash, repo] = [`e2e-${uid(6)}`, `local ${uid(6)}`, await tempRepo()];
  try {
    await page.goto("/dashboard");
    await openManage(page);
    await page.getByTestId("workspace-name-input").fill(ws);
    await page.getByTestId("ws-local-path").fill(repo);
    await page.getByTestId("ws-subfolder").fill("reports");
    await page.getByTestId("workspace-create").click();
    await expect(page.getByTestId("workspace-switcher")).toContainText(ws);

    const saved = await api(`${baseURL}/api/dashboards`, { json: { name: dash, html: "<p>x</p>", queries: {}, workspace: ws } });
    expect(saved.body.committed).toBe(true);
    expect(readFileSync(join(repo, "reports", "dashboards", dash, "dashboard.html"), "utf8")).toBe("<p>x</p>");
    expect(execFileSync("git", ["log", "-1", "--format=%s"], { cwd: repo, encoding: "utf8" }).trim()).toBe(`store dashboard ${dash}`);

    // A repo of yours: Restore lists the commit, and Sync is yours to run with git.
    await page.goto(`/dashboard?name=${encodeURIComponent(dash)}`);
    await page.getByTestId("git-restore-toggle").click();
    await expect(page.getByTestId("git-revision-row")).toHaveCount(1);
    await page.keyboard.press("Escape");
    await openManage(page);
    await expect(page.getByTestId("ws-local-path")).toHaveValue(repo);
    await expect(page.getByTestId("ws-folder")).toContainText(repo);
    await expect(page.getByTestId("ws-subfolder")).toHaveValue("reports");
    await expect(page.getByTestId("workspace-sync")).toHaveCount(0);
  } finally {
    await dropWorkspace(baseURL, ws, [`dashboards/${encodeURIComponent(dash)}`]);
    rmSync(repo, { recursive: true, force: true });
  }
});

// req: gitsync, sync
// req: gitsync, sync, conflict
test("Sync brings in the remote's items, and a conflict is left open until cancelled", async ({ page, baseURL }) => {
  // Two workspaces on one remote stand in for two QueryViews.
  const [here, there, remote] = [`e2e-${uid(6)}`, `e2e-${uid(6)}`, await tempRepo(true)];
  const [fresh, clash] = [`fresh_${uid(6)}`, `clash_${uid(6)}`];
  const save = (name: string, script: string, workspace: string, ok?: false) =>
    api(`${baseURL}/api/scripts`, { json: { name, script, workspace }, ok });
  const scriptText = async (name: string) =>
    (await api(`${baseURL}/api/scripts/${name}?workspace=${here}`, { ok: false })).body.script;
  try {
    for (const name of [here, there]) await api(`${baseURL}/api/workspaces`, { json: { name, remote } });
    await save(fresh, "SELECT 1", there);
    await api(`${baseURL}/api/git/sync`, { json: { workspace: there } });

    await page.goto("/dashboard");
    await switchWorkspace(page, here);
    await openManage(page);
    await page.getByTestId("workspace-sync").click();
    await expect(page.getByTestId("workspace-sync-note")).toContainText("merged the remote");
    expect(await scriptText(fresh)).toBe("SELECT 1");

    // The same script saved on both sides: the next Sync stops on it.
    await save(clash, "SELECT there", there);
    await api(`${baseURL}/api/git/sync`, { json: { workspace: there } });
    await save(clash, "SELECT here", here);
    await page.getByTestId("workspace-sync").click();
    const notice = page.getByTestId("git-conflict-notice");
    await expect(notice).toContainText(`script ${clash}`);
    await expect(notice).toContainText("Ask your agent to resolve the git conflict in this folder.");
    const { path } = (await api(`${baseURL}/api/git/status?workspace=${here}`)).body;
    await expect(page.getByTestId("git-conflict-path")).toHaveText(path);
    expect((await save(fresh, "SELECT 2", here, false)).status).toBe(409); // no save until it is closed

    await page.getByTestId("git-cancel-sync").click();
    await expect(notice).toBeHidden();
    await expect(page.getByTestId("workspace-conflicts")).toHaveCount(0);
    await expect(page.getByTestId("git-unsynced")).toHaveText("↑1");
    expect(await scriptText(clash)).toBe("SELECT here");
  } finally {
    await dropWorkspace(baseURL, here, [`scripts/${fresh}`, `scripts/${clash}`]);
    await dropWorkspace(baseURL, there, [`scripts/${fresh}`, `scripts/${clash}`]);
    rmSync(remote, { recursive: true, force: true });
  }
});

// req: workspace, manage, remote, unrelated
test("setting a remote with an unrelated history asks before joining", async ({ page, baseURL }) => {
  const [here, there, remote] = [`e2e-${uid(6)}`, `e2e-${uid(6)}`, await tempRepo(true)];
  const [mine, theirs] = [`mine_${uid(6)}`, `theirs_${uid(6)}`];
  const names = async () =>
    (await api(`${baseURL}/api/scripts?workspace=${here}`)).body.scripts.map((s: { name: string }) => s.name);
  try {
    await api(`${baseURL}/api/workspaces`, { json: { name: there, remote } });
    await api(`${baseURL}/api/scripts`, { json: { name: theirs, script: "SELECT 1", workspace: there } });
    await api(`${baseURL}/api/git/sync`, { json: { workspace: there } });
    await api(`${baseURL}/api/workspaces`, { json: { name: here } });
    await api(`${baseURL}/api/scripts`, { json: { name: mine, script: "SELECT 2", workspace: here } });

    await page.goto("/dashboard");
    await switchWorkspace(page, here);
    await openManage(page);
    await page.getByTestId("workspace-remote-input").fill(remote);
    let asked = page.waitForEvent("dialog");
    await page.getByTestId("workspace-save").click();
    await (await asked).dismiss(); // declined: nothing is set
    expect(await names()).toEqual([mine]);
    const listed = (await api(`${baseURL}/api/workspaces`)).body.workspaces;
    expect(listed.find((w: { name: string }) => w.name === here).remote).toBeNull();

    asked = page.waitForEvent("dialog");
    await page.getByTestId("workspace-save").click();
    await (await asked).accept();
    await expect.poll(names).toEqual([mine, theirs]);
  } finally {
    await dropWorkspace(baseURL, here, [`scripts/${mine}`, `scripts/${theirs}`]);
    await dropWorkspace(baseURL, there, [`scripts/${mine}`, `scripts/${theirs}`]);
    rmSync(remote, { recursive: true, force: true });
  }
});

// req: export, workspace
// req: export, format, kind
// req: export, format, all or nothing
test("a workspace exports and imports as YAML, a malformed file changing nothing", async ({ page, baseURL }, testInfo) => {
  const [ws, dash] = [`e2e-${uid(6)}`, `ws yaml ${uid(6)}`];
  const save = (html: string) =>
    api(`${baseURL}/api/dashboards`, { json: { name: dash, html, queries: {}, workspace: ws } });
  const stored = async () =>
    (await api(`${baseURL}/api/dashboards/${encodeURIComponent(dash)}?workspace=${ws}`)).body.html;
  await api(`${baseURL}/api/workspaces`, { json: { name: ws } });
  await save("<p>v1</p>");
  try {
    await page.goto("/connect", { waitUntil: "networkidle" });
    await switchWorkspace(page, ws);
    await page.getByTestId("workspace-switcher").click();
    await page.getByTestId("workspace-manage").click();
    const [download] = await Promise.all([page.waitForEvent("download"), page.getByTestId("yaml-export").click()]);
    expect(download.suggestedFilename()).toBe(`${ws}.workspace.yaml`);
    const saved = testInfo.outputPath("renamed.yaml"); // the content says what it is, not the name
    await download.saveAs(saved);
    const text = readFileSync(saved, "utf8");
    expect(text).toContain("kind: workspace");

    await save("<p>v2</p>");
    const bad = testInfo.outputPath("bad.yaml");
    writeFileSync(bad, `${text}  - {name: no html}\n`);
    await page.getByTestId("yaml-import-file").setInputFiles(bad);
    await expect(page.getByTestId("yaml-import")).not.toHaveText("Imported");
    await expect.poll(async () => page.locator("body").innerText()).toContain("html");
    expect(await stored()).toBe("<p>v2</p>");
    await page.getByTestId("yaml-import-file").setInputFiles(saved);
    await expect(page.getByTestId("yaml-import")).toHaveText("Imported");
    expect(await stored()).toBe("<p>v1</p>");
  } finally {
    await api(`${baseURL}/api/dashboards/${encodeURIComponent(dash)}?workspace=${ws}`, { method: "DELETE", ok: false });
    await api(`${baseURL}/api/workspaces/${ws}`, { method: "DELETE", ok: false });
  }
});

// req: app, popovers, close
// req: app, popovers, unsaved
test("popovers close on outside click and escape", async ({ page }) => {
  // The header dropdowns close when the click (or Escape) lands outside them,
  // not only on their own trigger.
  await page.goto("/connect", { waitUntil: "networkidle" });
  const switcher = page.getByTestId("workspace-switcher");
  const option = page.getByTestId("workspace-option").first();
  // The page's empty left edge: the header popovers open on the right.
  const clickOutside = () => page.mouse.click(5, 400);

  // Workspace dropdown: a click elsewhere on the page closes it...
  await switcher.click();
  await expect(option).toBeVisible();
  await clickOutside();
  await expect(option).toHaveCount(0);

  // ...and so does Escape.
  await switcher.click();
  await expect(option).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(option).toHaveCount(0);

  // The manage panel dismisses the same way while untouched...
  await switcher.click();
  await page.getByTestId("workspace-manage").click();
  const nameInput = page.getByTestId("workspace-name-input");
  await expect(nameInput).toBeVisible();
  await clickOutside();
  await expect(nameInput).toHaveCount(0);

  // ...but once it holds unsaved input, an outside click and Escape both
  // leave it alone; its own Close dismisses it.
  await switcher.click();
  await page.getByTestId("workspace-manage").click();
  await page.getByTestId("workspace-branch-input").fill("draft");
  await clickOutside();
  await page.keyboard.press("Escape");
  await expect(nameInput).toBeVisible();
  await page.getByRole("button", { name: "Close" }).click();
  await expect(nameInput).toHaveCount(0);
});
