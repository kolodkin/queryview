// Workspaces, git sync controls and popovers: none needs a database. The YAML
// and git round trips are in acceptance.spec.ts.
import { readFileSync, writeFileSync } from "node:fs";
import { api, expect, gitConfigured, sessionId, switchWorkspace, test, uid } from "./fixtures";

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

// Git sync: in CI a loopback git daemon (start-git-daemon action) serves a
// remote the backend fixture points the default workspace at, so the
// save/restore round trip (acceptance.spec.ts) runs; on an unconfigured stack
// that test skips and Restore renders disabled.
// req: gitsync, remote, none
test("git controls disabled when unconfigured", async ({ page, baseURL }) => {
  test.skip(await gitConfigured(baseURL!), "git sync is configured; disabled-state not applicable");
  await page.goto("/dashboard");
  await expect(page.getByTestId("git-restore-toggle")).toBeDisabled();
  await expect(page.getByTestId("git-commit")).toHaveCount(0); // Save commits
});

// req: gitsync, sync, imported
// req: gitsync, conflict, kept
// req: gitsync, conflict, settled
test("Sync from repo imports what is new and marks what differs", async ({ page, baseURL }) => {
  test.skip(!(await gitConfigured(baseURL!)), "git sync is not configured for this stack");
  // Another workspace on the same remote and branch stands in for another QueryView.
  const [ws, fresh, clash] = [`e2e-${uid(6)}`, `sync new ${uid(6)}`, `sync clash ${uid(6)}`];
  const { workspaces } = (await api(`${baseURL}/api/workspaces`)).body;
  const branch = workspaces.find((w: { name: string }) => w.name === "default").branch;
  await api(`${baseURL}/api/workspaces`, { json: { name: ws, remote: process.env.E2E_GIT_REMOTE, branch } });
  const save = (name: string, html: string, workspace: string) =>
    api(`${baseURL}/api/dashboards`, { json: { name, html, queries: {}, workspace } });
  const importHere = (name: string, html: string) =>
    fetch(`${baseURL}/api/import`, { method: "POST", body: `kind: dashboard\nname: ${name}\nhtml: ${html}\nqueries: {}\n` });
  const conflict = page.getByTestId("workspace-conflicts");
  try {
    expect((await importHere(clash, "<p>mine</p>")).ok).toBe(true); // Import never commits
    await save(clash, "<p>theirs</p>", ws);
    await save(fresh, "<p>new</p>", ws);

    await page.goto("/dashboard", { waitUntil: "networkidle" });
    await page.getByTestId("workspace-switcher").click();
    await page.getByTestId("workspace-manage").click();
    await page.getByTestId("workspace-sync").click();
    await expect(page.getByTestId("workspace-sync-note")).toContainText("Synced");
    expect((await api(`${baseURL}/api/dashboards/${encodeURIComponent(fresh)}`)).body.html).toBe("<p>new</p>");
    expect((await api(`${baseURL}/api/dashboards/${encodeURIComponent(clash)}`)).body.html).toBe("<p>mine</p>");
    await conflict.click();
    await expect(page.getByTestId("workspace-conflicts-panel")).toContainText(clash);

    // Saving the local copy settles it.
    await save(clash, "<p>mine</p>", "default");
    await page.reload();
    await expect(page.getByTestId("workspace-switcher")).toBeVisible();
    await expect(conflict).toHaveCount(0);
  } finally {
    for (const n of [fresh, clash]) {
      await api(`${baseURL}/api/dashboards/${encodeURIComponent(n)}`, { method: "DELETE", ok: false });
      await api(`${baseURL}/api/dashboards/${encodeURIComponent(n)}?workspace=${ws}`, { method: "DELETE", ok: false });
    }
    await api(`${baseURL}/api/workspaces/${ws}`, { method: "PATCH", json: { remote: null }, ok: false });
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
