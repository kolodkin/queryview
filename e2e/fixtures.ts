import { execFile, spawn } from "node:child_process";
import { createWriteStream, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { promisify } from "node:util";
import { gzipSync } from "node:zlib";
import { test as base, expect, type BrowserContext, type FrameLocator, type Page } from "@playwright/test";

export { expect };

// The backend's virtualenv (`uv sync`): its server, and the Python that seeds
// DuckDB/SQLite/Postgres/MySQL/Neo4j with the drivers the backend already depends on. In
// the release gate the installed wheel's server is what lives there.
const VENV_BIN = resolve(import.meta.dirname, "..", ".venv", "bin");

// Coordinates default to the connection-form defaults the suite uses.
export const CH_HOST = process.env.CLICKHOUSE_HOST ?? "localhost";
export const CH_PORT = process.env.CLICKHOUSE_PORT ?? "8123";
export const CH_USER = process.env.CLICKHOUSE_USER ?? "default";
export const CH_PASSWORD = process.env.CLICKHOUSE_PASSWORD ?? "";
const PG_HOST = process.env.PG_HOST ?? "localhost";
const PG_PORT = process.env.PG_PORT ?? "5432";
const PG_USER = process.env.PG_USER ?? "postgres";
const PG_PASSWORD = process.env.PG_PASSWORD ?? "";
const MY_HOST = process.env.MYSQL_HOST ?? "localhost";
const MY_PORT = process.env.MYSQL_PORT ?? "3306";
const MY_USER = process.env.MYSQL_USER ?? "root";
const MY_PASSWORD = process.env.MYSQL_PASSWORD ?? "";
// Neo4j as CI and claudeai/setup_neo4j.sh run it: authentication off, so no login.
export const NEO_HOST = process.env.NEO4J_HOST ?? "localhost";
export const NEO_PORT = process.env.NEO4J_PORT ?? "7687";
export const NEO_USER = process.env.NEO4J_USER ?? "";
export const NEO_PASSWORD = process.env.NEO4J_PASSWORD ?? "";

// Not `test`: a name that generic may already hold someone's data, and the
// seeding drops it. Each worker seeds (and drops) its own database, so one
// worker's teardown can't pull the table out from under another's test.
// Postgres and MySQL use the same name. Read in a test, never at import time.
const dbName = (index: number) => `qvtest_${index}`;
export const chDb = () => dbName(test.info().parallelIndex);

// --- HTTP ------------------------------------------------------------------

type Json = Record<string, any>;

/** Call the app's REST API; throws on a non-2xx unless `ok: false` is passed. */
export async function api(
  url: string,
  opts: { method?: string; json?: unknown; headers?: Record<string, string>; ok?: false } = {},
): Promise<{ status: number; body: any }> {
  const method = opts.method ?? (opts.json === undefined ? "GET" : "POST");
  const res = await fetch(url, {
    method,
    headers: { "content-type": "application/json", ...opts.headers },
    body: opts.json === undefined ? undefined : JSON.stringify(opts.json),
    signal: AbortSignal.timeout(10_000),
  });
  const text = await res.text();
  if (opts.ok !== false && !res.ok) throw new Error(`${method} ${url} -> ${res.status}: ${text}`);
  let body: any = text;
  try {
    body = JSON.parse(text);
  } catch {
    // not JSON
  }
  return { status: res.status, body };
}

/** Call one tool over the real MCP endpoint (stateless streamable HTTP), the
 * way an agent does, and return its JSON result. */
export async function mcpCall(baseURL: string, tool: string, args: Json): Promise<Json> {
  const res = await fetch(`${baseURL}/mcp/`, {
    method: "POST",
    headers: { "content-type": "application/json", accept: "application/json, text/event-stream" },
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: tool, arguments: args } }),
    signal: AbortSignal.timeout(30_000),
  });
  const text = await res.text();
  // An SSE reply carries the JSON-RPC message on its `data:` line.
  const data = text.startsWith("{") ? text : text.split("\n").find((l) => l.startsWith("data:"))?.slice(5);
  if (!res.ok || !data) throw new Error(`MCP ${tool} -> ${res.status}: ${text}`);
  const msg = JSON.parse(data);
  expect(msg.error, JSON.stringify(msg)).toBeUndefined();
  expect(msg.result.isError, JSON.stringify(msg)).toBeFalsy();
  return JSON.parse(msg.result.content[0].text);
}

/** Run a statement against ClickHouse over HTTP. POST allows writes (the GET
 * interface is read-only by default), so seeding/teardown go through here. */
export async function chExec(sql: string): Promise<void> {
  const auth = Buffer.from(`${CH_USER}:${CH_PASSWORD}`).toString("base64");
  const res = await fetch(`http://${CH_HOST}:${CH_PORT}/`, {
    method: "POST",
    body: sql,
    headers: { authorization: `Basic ${auth}` },
    signal: AbortSignal.timeout(10_000),
  });
  if (!res.ok) throw new Error(`ClickHouse: ${await res.text()}`);
}

// --- Seeding through the backend's Python ----------------------------------

const PY_EXEC = `
import sys
kind, target, *stmts = sys.argv[1:]
if kind == "postgres":
    import asyncio, os, asyncpg
    async def go():
        c = await asyncpg.connect(host=os.environ["PG_HOST"], port=int(os.environ["PG_PORT"]),
            user=os.environ["PG_USER"], password=os.environ["PG_PASSWORD"] or None, database=target)
        try:
            for s in stmts:
                await c.execute(s)
        finally:
            await c.close()
    asyncio.run(go())
elif kind == "mysql":
    import os, pymysql
    c = pymysql.connect(host=os.environ["MY_HOST"], port=int(os.environ["MY_PORT"]), user=os.environ["MY_USER"],
        password=os.environ["MY_PASSWORD"], database=target or None, autocommit=True)
    with c.cursor() as cur:
        for s in stmts:
            cur.execute(s)
    c.close()
elif kind == "neo4j":
    import os, neo4j
    auth = (os.environ["NEO_USER"], os.environ["NEO_PASSWORD"]) if os.environ["NEO_USER"] else None
    with neo4j.GraphDatabase.driver(f"bolt://{os.environ['NEO_HOST']}:{os.environ['NEO_PORT']}", auth=auth) as d:
        with d.session(database=target) as s:
            for stmt in stmts:
                s.run(stmt).consume()
else:
    import duckdb, sqlite3
    con = (duckdb if kind == "duckdb" else sqlite3).connect(target)
    for s in stmts:
        con.execute(s)
    con.commit()
    con.close()
`;

/** Run statements on Postgres/MySQL/Neo4j database `target` ("" for none), or a DuckDB/SQLite file. */
export async function dbExec(
  kind: "postgres" | "mysql" | "neo4j" | "duckdb" | "sqlite",
  target: string,
  ...stmts: string[]
): Promise<void> {
  await promisify(execFile)(join(VENV_BIN, "python"), ["-c", PY_EXEC, kind, target, ...stmts], {
    env: {
      ...process.env,
      ...{ PG_HOST, PG_PORT, PG_USER, PG_PASSWORD, MY_HOST, MY_PORT, MY_USER, MY_PASSWORD },
      ...{ NEO_HOST, NEO_PORT, NEO_USER, NEO_PASSWORD },
    },
  });
}

const ITEMS_DDL = (t: string) => `CREATE TABLE ${t} (id INTEGER, name TEXT)`;
const ITEMS_ROWS = (t: string) => `INSERT INTO ${t} VALUES (1,'alpha'),(2,'beta'),(3,'gamma')`;

// Neo4j Community has one user database, shared by every run: the suite owns
// only the nodes under these labels, and seeds them once per run.
const GRAPH_DROP = "MATCH (n) WHERE n:QvPerson OR n:QvCompany OR n:QvProduct OR n:QvTmp OR n:QvScript DETACH DELETE n";
const GRAPH = `CREATE
  (ada:QvPerson {name: 'Ada', age: 34}), (ben:QvPerson {name: 'Ben', age: 41}), (chloe:QvPerson {name: 'Chloe', age: 29}),
  (labs:QvCompany {name: 'Northwind Labs'}), (harbor:QvCompany {name: 'Blue Harbor'}), (atlas:QvProduct {name: 'Atlas'}),
  (ada)-[:KNOWS {since: 2016}]->(ben), (ben)-[:KNOWS {since: 2021}]->(chloe),
  (ada)-[:WORKS_AT {role: 'engineer'}]->(labs), (ben)-[:WORKS_AT {role: 'designer'}]->(labs),
  (chloe)-[:WORKS_AT {role: 'analyst'}]->(harbor), (labs)-[:MAKES]->(atlas)`;

/** Seed the graph in the first worker that asks; the run's others wait for it.
 * It stays afterwards, since no worker knows it is the last to use it, and the
 * next run replaces it. */
async function seedGraphOnce(): Promise<void> {
  const lock = join(tmpdir(), `qv-e2e-graph-${process.env.E2E_RUN_ID}`);
  const done = join(lock, "done");
  try {
    mkdirSync(lock);
  } catch {
    await expect.poll(() => existsSync(done), { message: "another worker seeds the graph", timeout: 30_000 }).toBe(true);
    return;
  }
  await dbExec("neo4j", "neo4j", GRAPH_DROP, GRAPH);
  writeFileSync(done, "");
}

// --- Navigation helpers ----------------------------------------------------

/** Open the app on the Connect page. A previous test's connection can resume
 * on load, so connect flows navigate there explicitly. */
export async function openConnect(page: Page): Promise<void> {
  // No networkidle: the nav renders only once the session is attached.
  await page.goto("/");
  await page.getByTestId("nav-connect").click();
  await expect(page.getByTestId("connect-page")).toBeVisible();
}

/** The servers the suite uses, as connection configs. */
const SERVERS: Record<string, Record<string, string>> = {
  clickhouse: { host: CH_HOST, port: CH_PORT, username: CH_USER, password: CH_PASSWORD },
  postgres: { host: PG_HOST, port: PG_PORT, username: PG_USER, password: PG_PASSWORD },
  mysql: { host: MY_HOST, port: MY_PORT, username: MY_USER, password: MY_PASSWORD },
  neo4j: { host: NEO_HOST, port: NEO_PORT, username: NEO_USER, password: NEO_PASSWORD },
};
const FORM_PREFIX: Record<string, string> = { clickhouse: "ch", postgres: "pg", mysql: "my", neo4j: "neo" };

/** Open a driver's connection form through the Connect page's "+ New" menu and
 * point it at the suite's server: the form defaults are a passwordless
 * localhost login. */
export async function startNewConnection(page: Page, driver: string): Promise<void> {
  await page.getByTestId("new-menu-toggle").click();
  await page.getByTestId("new-menu").getByTestId(`new-conn-${driver}`).click();
  for (const [field, value] of Object.entries(SERVERS[driver] ?? {}))
    await page.getByTestId(`${FORM_PREFIX[driver]}-${field}`).fill(value);
}

/** For federated dashboards: a `marks(v)` table on the worker's ClickHouse
 * ('from-clickhouse') and Postgres ('from-postgres') databases, and a saved
 * Postgres connection `name` on that database, made from another session `sid`
 * (so a tab under test holds no unlock token for it). `drop()` deletes it and
 * the tables. */
export async function savePostgresMarks(baseURL: string | undefined, seeds: Seeds) {
  const ch = await seeds.testDb();
  const pg = await seeds.pgDb();
  await chExec(`DROP TABLE IF EXISTS ${ch}.marks`);
  await chExec(`CREATE TABLE ${ch}.marks (v String) ENGINE = Memory`);
  await chExec(`INSERT INTO ${ch}.marks VALUES ('from-clickhouse')`);
  await dbExec("postgres", pg, "DROP TABLE IF EXISTS marks", "CREATE TABLE marks (v TEXT)", "INSERT INTO marks VALUES ('from-postgres')");
  const name = `pg-${uid()}`;
  const sid = `e2e-pg-${uid()}`;
  const headers = { "X-QV-Session": sid };
  await api(`${baseURL}/api/db/connect`, {
    json: { type: "postgres", name, ...SERVERS.postgres, database: pg },
    headers,
  });
  // The worker's databases are shared by its later tests (the explorer counts tables).
  const drop = async () => {
    await api(`${baseURL}/api/db/connections`, { method: "DELETE", json: { name }, ok: false });
    await chExec(`DROP TABLE IF EXISTS ${ch}.marks`);
    await dbExec("postgres", pg, "DROP TABLE IF EXISTS marks");
  };
  return { name, sid, headers, drop };
}

/** A saved ClickHouse connection on the worker's server, made from another
 * session; `drop()` deletes it. */
export async function saveClickhouse(baseURL: string) {
  const name = `ch-${uid()}`;
  await api(`${baseURL}/api/db/connect`, {
    json: { type: "clickhouse", name, ...SERVERS.clickhouse },
    headers: { "X-QV-Session": `e2e-ch-${uid()}` },
  });
  const drop = () => api(`${baseURL}/api/db/connections`, { method: "DELETE", json: { name }, ok: false });
  return { name, drop };
}

/** Connect to ClickHouse and stop on the database picker. */
export async function openClickhousePicker(page: Page): Promise<void> {
  await openConnect(page);
  await startNewConnection(page, "clickhouse");
  await expect(page.getByTestId("clickhouse-form")).toBeVisible();
  await page.getByTestId("ch-connect").click();
  await expect(page.getByTestId("db-picker")).toBeVisible();
}

export const dashboardFrame = (page: Page): FrameLocator => page.frameLocator('[data-testid="dashboard-frame"]');

/** A query entry: SQL, or (federated) the SQL on a named connection. */
export type Entry = string | { connection: string; query: string; database?: string };
export type Dash = { name: string; html: string; queries: Record<string, Entry>; params?: unknown[] };

/** Save a dashboard through the REST mirror and open it; returns its frame. */
export async function openDashboard(page: Page, baseURL: string | undefined, dash: Dash): Promise<FrameLocator> {
  await api(`${baseURL}/api/dashboards`, { json: dash });
  await page.getByTestId("nav-dashboard").click();
  await page.getByTestId("dashboard-select").selectOption(dash.name);
  return dashboardFrame(page);
}

/** The results frame inside the Edit queries popup. */
export const queryPopupFrame = (page: Page): FrameLocator => page.frameLocator('[data-testid="dash-sql-frame"]');

/** Close the Edit queries popup. Waits two frames: the dashboard's frame is
 * out of process, and a click sent to it before the browser has drawn the
 * popup's removal still lands on the popup's backdrop and is lost. */
// Hold every request to `url` until the returned release is called.
export async function holdRoute(page: Page, url: string): Promise<() => void> {
  let release = () => {};
  const held = new Promise<void>((r) => (release = r));
  await page.route(url, async (route) => {
    await held;
    await route.continue();
  });
  return release;
}

export async function closeQueries(page: Page): Promise<void> {
  await page.getByTestId("dash-sql-close").click();
  await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
}

/** Open a New query draft (ad-hoc SQL: one `<qv-select-view>`) from wherever
 * the test is, as `/dashboard?new` does, without a reload; closes the query
 * popup it opens with and returns the draft's frame. */
export async function openNewQuery(page: Page): Promise<FrameLocator> {
  await page.evaluate(() => {
    history.pushState(null, "", "/dashboard?new");
    dispatchEvent(new PopStateEvent("popstate"));
  });
  await closeQueries(page);
  return dashboardFrame(page);
}

/** Type SQL into the Edit queries popup, Execute it and close the popup. */
export async function executeSql(page: Page, sql: string): Promise<void> {
  await page.getByTestId("dashboard-edit-queries").click();
  await page.getByTestId("dash-sql").fill(sql);
  await page.getByTestId("dash-sql-execute").click();
  await closeQueries(page);
}

/** Arm remote control with the agent icon and return the session id. */
export async function armRemote(page: Page): Promise<string> {
  const toggle = page.getByTestId("agent-toggle");
  await toggle.click();
  // The id appears once the channel is open.
  await expect(toggle).toHaveAttribute("data-session-id", /./);
  return (await toggle.getAttribute("data-session-id"))!;
}

export const tableRow = (page: Page, name: string) =>
  page.locator(`[data-testid="explorer-table"][data-table="${name}"]`);
/** The one folder the suite's own backends list in AGENT_FILE_PATHS; the seeded files are in it. */
export const AGENT_DIR = join(tmpdir(), "qv-e2e-agent");
/** A random hex string for a unique test name (a table, a dashboard, a workspace). */
export const uid = (n = 8) => crypto.randomUUID().replace(/-/g, "").slice(0, n);
export const connCard = (page: Page, name: string) => page.locator(`[data-testid="conn-card"][data-conn="${name}"]`);

/** Whether git sync is configured: the backend fixture points the default
 * workspace at E2E_GIT_REMOTE when it is set. */
export const gitConfigured = async (baseURL: string) =>
  Boolean((await api(`${baseURL}/api/git/status`)).body.configured);

/** The text of `path` on the default workspace's git branch, or null without it. */
export async function remoteText(baseURL: string, path: string): Promise<string | null> {
  const { workspaces } = (await api(`${baseURL}/api/workspaces`)).body as { workspaces: { name: string; branch: string }[] };
  const branch = workspaces.find((w) => w.name === "default")!.branch;
  const dir = mkdtempSync(join(tmpdir(), "qv-remote-"));
  try {
    await promisify(execFile)("git", ["clone", "-q", "--depth", "1", "--branch", branch, process.env.E2E_GIT_REMOTE!, dir]);
    return readFileSync(join(dir, path), "utf8");
  } catch {
    return null;
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

export async function switchWorkspace(page: Page, ws: string): Promise<void> {
  await page.getByTestId("workspace-switcher").click();
  await page.getByTestId("workspace-option").filter({ hasText: ws }).click();
  await expect(page.getByTestId("workspace-switcher")).toContainText(ws);
}

/** Save the Scripts page's text under a new `name`, answering Save's prompt. */
export async function saveScriptAs(page: Page, name: string): Promise<void> {
  page.once("dialog", (d) => d.accept(name));
  await page.getByTestId("script-save").click();
  await expect(page.getByTestId("script-save")).toHaveText("Saved");
}

export async function dropScript(baseURL: string | undefined, name: string, workspace = "default"): Promise<void> {
  await api(`${baseURL}/api/scripts/${name}?workspace=${workspace}`, { method: "DELETE", ok: false });
}

export const sessionId = (page: Page): Promise<string> =>
  page.evaluate(() => sessionStorage.getItem("qv_session")!);

// --- Drivers ---------------------------------------------------------------

export type DriverCase = {
  id: string; // also names its form: `${id}-form`
  connectTestid: string; // the Connect button testid
  seed: keyof Seeds; // the `seeds` entry that seeds an `items` table
  pathField?: string; // a file-path field to fill with the seed; without one, a database picker
};

// Every case seeds the same `items(id, name)` table with alpha/beta/gamma.
export const CASES: DriverCase[] = [
  { id: "clickhouse", connectTestid: "ch-connect", seed: "testDb" },
  { id: "postgres", connectTestid: "pg-connect", seed: "pgDb" },
  { id: "mysql", connectTestid: "my-connect", seed: "myDb" },
  { id: "duckdb", connectTestid: "duck-connect", seed: "duckdb", pathField: "duck-path" },
  { id: "sqlite", connectTestid: "sq-connect", seed: "sqlite", pathField: "sq-path" },
];
export const caseById = (id: string) => CASES.find((c) => c.id === id)!;
export const DUCK = caseById("duckdb");
export const CH = caseById("clickhouse");

/** Each test's seeded session, for connecting it before its page loads. */
const sessions = new WeakMap<BrowserContext, { baseURL: string; sid: string }>();

/** Connect the test's session through the API, pick `database` if given, and
 * open the app on the Explorer: where the form leaves you, without the clicks.
 * The form itself is tested in acceptance.spec.ts, "a new connection is saved". */
async function connectSession(page: Page, config: Record<string, unknown>, database?: string): Promise<void> {
  const { baseURL, sid } = sessions.get(page.context())!;
  const headers = { "X-QV-Session": sid };
  const { body } = await api(`${baseURL}/api/db/connect`, { json: config, headers });
  expect(body.ok, body.message).toBe(true);
  if (database) await api(`${baseURL}/api/db/database`, { json: { database }, headers });
  await page.goto("/explorer");
  await expect(page.getByTestId("connection-status")).toContainText(database ? `· ${database}` : String(config.type));
}

export async function connect(page: Page, c: DriverCase, seed: string, readOnly = false): Promise<void> {
  const config = c.pathField ? { path: seed } : SERVERS[c.id];
  await connectSession(page, { type: c.id, ...config, read_only: readOnly }, c.pathField ? undefined : chDb());
}

/** Connect to Neo4j on its `neo4j` database. Not a `CASES` entry: those
 * run SQL against an `items` table. */
export const connectNeo4j = (page: Page): Promise<void> =>
  connectSession(page, { type: "neo4j", ...SERVERS.neo4j }, "neo4j");

/** Connect to the mock GraphQL API at `url` (`seeds.graphql()`), on one of its
 * `paths` (`graphql_mock`). */
export const connectGraphql = (page: Page, url: string, path = "/graphql"): Promise<void> =>
  connectSession(page, { type: "graphql", url: `${url}${path}` });

/** Start the mock GraphQL server the backend tests use
 * (`queryview.drivers.graphql_mock`) on a free port. */
async function startGraphqlMock(): Promise<{ url: string; stop: () => void }> {
  const proc = spawn(join(VENV_BIN, "python"), ["-m", "queryview.drivers.graphql_mock"], {
    stdio: ["ignore", "pipe", "pipe"],
  });
  let output = "";
  const port = await new Promise<string>((ok, fail) => {
    const read = (chunk: Buffer) => {
      output += chunk;
      const m = /listening on (\d+)/.exec(output);
      if (m) ok(m[1]);
    };
    proc.stdout.on("data", read);
    proc.stderr.on("data", read);
    proc.once("exit", () => fail(new Error(`the mock GraphQL server did not start:\n${output}`)));
  });
  return { url: `http://127.0.0.1:${port}`, stop: () => void proc.kill() };
}

/** Start a server (`queryview`, `queryview-server`) on a free port and
 * a throwaway DATA_DIR, with `env(dataDir)` added to its environment. A
 * `keptDataDir` is used instead and outlives the server: a restart on it. */
async function startServer(
  name: string,
  env: (dataDir: string) => Promise<Record<string, string>> | Record<string, string> = () => ({}),
  keptDataDir?: string,
): Promise<{ url: string; dataDir: string; stop: () => Promise<void> }> {
  const bin = join(VENV_BIN, name);
  if (!existsSync(bin)) throw new Error(`${bin} not found: run \`uv sync\` first`);
  const port = await new Promise<number>((ok) => {
    const srv = createServer().listen(0, () => {
      const p = (srv.address() as { port: number }).port;
      srv.close(() => ok(p));
    });
  });
  const dataDir = keptDataDir ?? mkdtempSync(join(tmpdir(), "qv-e2e-data-"));
  const logPath = join(dataDir, "backend.log");
  const log = createWriteStream(logPath);
  const proc = spawn(bin, [], {
    env: { ...process.env, PORT: String(port), DATA_DIR: dataDir, ...(await env(dataDir)) },
    stdio: ["ignore", "pipe", "pipe"],
  });
  proc.stdout.pipe(log);
  proc.stderr.pipe(log);
  const exited = new Promise((r) => proc.once("exit", r));
  const stop = async () => {
    if (proc.exitCode === null && proc.signalCode === null) {
      proc.kill();
      await Promise.race([exited, new Promise((r) => setTimeout(r, 10_000))]);
      if (proc.exitCode === null && proc.signalCode === null) proc.kill("SIGKILL");
    }
    log.end();
    if (!keptDataDir) rmSync(dataDir, { recursive: true, force: true });
  };
  const url = `http://localhost:${port}`;
  const deadline = Date.now() + 60_000;
  for (;;) {
    const up = await fetch(`${url}/api/health`, { signal: AbortSignal.timeout(1000) }).then(
      (r) => r.ok,
      () => false,
    );
    if (up) return { url, dataDir, stop };
    if (proc.exitCode !== null || Date.now() > deadline) {
      const output = readFileSync(logPath, "utf-8");
      await stop();
      throw new Error(`${name} did not come up:\n${output}`);
    }
    await new Promise((r) => setTimeout(r, 100));
  }
}

/** An app of the test's own, started with `env`: for what only a start reads. */
export const startApp = (env: Record<string, string>, keptDataDir?: string) =>
  startServer("queryview", () => ({ AGENT_FILE_PATHS: AGENT_DIR, ...env }), keptDataDir);

// --- The viewer server (docs/user_guide/viewer_server.md) ------------------------------------

const git = (cwd: string, ...args: string[]) => promisify(execFile)("git", args, { cwd });

export type Viewer = {
  url: string;
  /** Commit and push dashboards to the repo the server shows (`remove`: names to delete). */
  push(dashboards: Dash[], remove?: string[]): Promise<void>;
  stop(): Promise<void>;
};

/** Start `queryview-server` showing a fresh local repo holding `dashboards`,
 * on two SQLite connections: `local` (the `items` table) and `other` (the
 * same table, one row). It fetches every second. */
export async function startViewer(dashboards: Dash[]): Promise<Viewer> {
  let author = "";
  const push = async (changed: Dash[], remove: string[] = []) => {
    for (const d of changed) {
      const dir = join(author, "dashboards", d.name);
      mkdirSync(dir, { recursive: true });
      // JSON is YAML: no dumper needed.
      writeFileSync(join(dir, "meta.yaml"), JSON.stringify({ params: d.params ?? [] }));
      writeFileSync(join(dir, "dashboard.html"), d.html);
      writeFileSync(join(dir, "queries.yaml"), JSON.stringify(d.queries));
    }
    for (const name of remove) rmSync(join(author, "dashboards", name), { recursive: true });
    await git(author, "add", "-A");
    await git(author, "-c", "user.name=author", "-c", "user.email=author@example.internal", "commit", "-m", "dashboards");
    await git(author, "push", "origin", "HEAD:main");
  };
  const server = await startServer("queryview-server", async (dataDir) => {
    const remote = join(dataDir, "remote.git");
    author = join(dataDir, "author");
    await git(dataDir, "init", "--bare", "-b", "main", remote);
    await git(dataDir, "init", "-b", "main", author);
    await git(author, "remote", "add", "origin", remote);
    await push(dashboards);
    const local = join(dataDir, "local.sqlite");
    const other = join(dataDir, "other.sqlite");
    await dbExec("sqlite", local, ITEMS_DDL("items"), ITEMS_ROWS("items"));
    await dbExec("sqlite", other, ITEMS_DDL("items"), "INSERT INTO items VALUES (9,'omega')");
    const config = join(dataDir, "server.yaml");
    writeFileSync(
      config,
      JSON.stringify({
        git: { remote, sync_interval: 1 },
        connections: [
          { name: "local", type: "sqlite", path: local },
          { name: "other", type: "sqlite", path: other },
        ],
      }),
    );
    return { QV_CONFIG: config };
  });
  return { url: server.url, push, stop: server.stop };
}

// --- Fixtures --------------------------------------------------------------

type Seeds = {
  /** ClickHouse database `chDb()` with an `items` table; returns its name. */
  testDb(): Promise<string>;
  /** Postgres database `chDb()` with an `items` table; returns its name. */
  pgDb(): Promise<string>;
  /** MySQL database `chDb()` with an `items` table; returns its name. */
  myDb(): Promise<string>;
  /** The Neo4j database `neo4j` with a small graph: three `QvPerson`, two
   * `QvCompany`, one `QvProduct`, six relationships. Returns the database name. */
  graph(): Promise<string>;
  /** The base URL of this worker's mock GraphQL API: 250 `Item`s behind plain,
   * offset-, page- and cursor-paged fields, at `/graphql`; `/secure` needs the
   * token `/token` issues to client `qv` with secret `s3cret`. */
  graphql(): Promise<string>;
  /** A DuckDB file with an `items` table; returns its path. */
  duckdb(): Promise<string>;
  /** A SQLite file with the same `items` table. */
  sqlite(): Promise<string>;
  /** As duckdb, plus invented names too long for the sidebar's default width. */
  duckdbLongNames(): Promise<string>;
  /** Two CSVs at the root (alpha/beta/gamma plus one delta row) and a gzipped CSV in `sub/`. */
  folder(): Promise<string>;
  /** Two CSVs sharing `id` and `name` in a different order, one with an extra `city`. */
  mixedFolder(): Promise<string>;
  /** Twelve CSVs and twelve subfolders, two past an Explorer Max entries of 10. */
  wideFolder(): Promise<string>;
};

export const test = base.extend<
  { duckPage: Page; neo4jPage: Page; shot: (label: string) => Promise<void> },
  { backendURL: string; seeds: Seeds }
>({
  /** The app under test. BASE_URL points at one started separately (then run
   * with --workers 1). Unset, each worker starts its own backend on a free
   * port and a throwaway DATA_DIR, so workers never see each other's
   * connections, workspaces or sessions; only the database servers are shared. */
  backendURL: [
    async ({}, use) => {
      const backend = process.env.BASE_URL
        ? { url: process.env.BASE_URL, stop: async () => {} }
        : await startServer("queryview", () => {
            mkdirSync(AGENT_DIR, { recursive: true });
            return { AGENT_FILE_PATHS: AGENT_DIR };
          });
      try {
        // The suite saves, renames and deletes freely: never on someone's ~/.queryview.
        if (process.env.BASE_URL) {
          const health = (await (await fetch(`${backend.url}/api/health`)).json()) as { scratch?: boolean };
          if (!health.scratch) throw new Error(`${backend.url} runs on the default data dir; start it with DATA_DIR set`);
        }
        // Point the default workspace at the remote CI stood up, through the
        // same API a user would. Unset locally: git sync stays disabled. A
        // branch per worker, so workers never race each other's pushes.
        const remote = process.env.E2E_GIT_REMOTE;
        const json = { remote, branch: `e2e-${uid()}` };
        if (remote) await api(`${backend.url}/api/workspaces/default`, { method: "PATCH", json });
        await use(backend.url);
      } finally {
        await backend.stop();
      }
    },
    { scope: "worker", timeout: 90_000 },
  ],

  baseURL: async ({ backendURL }, use) => use(backendURL),

  /** Seeded databases, created on first use in a worker and dropped when it
   * ends. Each drops its target up front too, so a run left behind by a
   * crashed worker never leaks rows into this one. */
  seeds: [
    async ({}, use, workerInfo) => {
      mkdirSync(AGENT_DIR, { recursive: true });
      const tmp = mkdtempSync(join(AGENT_DIR, "seed-"));
      const db = dbName(workerInfo.parallelIndex);
      const memo = new Map<string, Promise<string>>();
      const once = (key: string, make: () => Promise<string> | string) => () => {
        if (!memo.has(key)) memo.set(key, Promise.resolve(make()));
        return memo.get(key)!;
      };
      const duck = async (name: string, ...tables: string[]) => {
        const path = join(tmp, `${name}.duckdb`);
        await dbExec("duckdb", path, ...tables.flatMap((t) => [ITEMS_DDL(t), ITEMS_ROWS(t)]));
        return path;
      };
      const dir = (name: string, files: Record<string, string | Buffer>) => {
        const root = join(tmp, name);
        for (const [rel, body] of Object.entries(files)) {
          mkdirSync(join(root, rel, ".."), { recursive: true });
          writeFileSync(join(root, rel), body);
        }
        return root;
      };
      const rows = "id,name\n1,alpha\n2,beta\n3,gamma\n";
      let mock: { url: string; stop: () => void } | undefined;
      const seeds: Seeds = {
        testDb: once("testDb", async () => {
          await chExec(`DROP DATABASE IF EXISTS ${db}`);
          await chExec(`CREATE DATABASE ${db}`);
          await chExec(`CREATE TABLE ${db}.items (id UInt32, name String) ENGINE = MergeTree ORDER BY id`);
          await chExec(ITEMS_ROWS(`${db}.items`));
          return db;
        }),
        pgDb: once("pgDb", async () => {
          await dbExec("postgres", "postgres", `DROP DATABASE IF EXISTS ${db} WITH (FORCE)`, `CREATE DATABASE ${db}`);
          await dbExec("postgres", db, ITEMS_DDL("items"), ITEMS_ROWS("items"));
          return db;
        }),
        myDb: once("myDb", async () => {
          await dbExec("mysql", "", `DROP DATABASE IF EXISTS ${db}`, `CREATE DATABASE ${db}`);
          await dbExec("mysql", db, ITEMS_DDL("items"), ITEMS_ROWS("items"));
          return db;
        }),
        graph: once("graph", async () => {
          await seedGraphOnce();
          return "neo4j";
        }),
        graphql: once("graphql", async () => {
          mock = await startGraphqlMock();
          return mock.url;
        }),
        duckdb: once("duckdb", () => duck("qv", "items")),
        sqlite: once("sqlite", async () => {
          const path = join(tmp, "qv.sqlite");
          await dbExec("sqlite", path, ITEMS_DDL("items"), ITEMS_ROWS("items"));
          return path;
        }),
        duckdbLongNames: once("duckdbLongNames", () =>
          duck("long", "items", "sales_reporting_monthly_rollup", "warehouse_shipment_reconciliation_log"),
        ),
        folder: once("folder", () =>
          dir("duck_folder", {
            "items.csv": rows,
            "extra.csv": "id,name\n4,delta\n",
            "sub/nested.csv.gz": gzipSync(rows),
          }),
        ),
        mixedFolder: once("mixedFolder", () =>
          dir("duck_mixed", { "a.csv": "id,name\n1,alpha\n2,beta\n", "b.csv": "name,id,city\ngamma,3,lisbon\n" }),
        ),
        wideFolder: once("wideFolder", () => {
          const files: Record<string, string> = {};
          for (let i = 1; i <= 12; i++) {
            const n = String(i).padStart(2, "0");
            files[`f${n}.csv`] = `id\n${i}\n`;
            mkdirSync(join(tmp, "duck_wide", `d${n}`), { recursive: true });
          }
          return dir("duck_wide", files);
        }),
      };
      await use(seeds);
      if (memo.has("testDb")) await chExec(`DROP DATABASE IF EXISTS ${db}`);
      if (memo.has("pgDb")) await dbExec("postgres", "postgres", `DROP DATABASE IF EXISTS ${db} WITH (FORCE)`);
      if (memo.has("myDb")) await dbExec("mysql", "", `DROP DATABASE IF EXISTS ${db}`);
      mock?.stop();
      rmSync(tmp, { recursive: true, force: true });
    },
    { scope: "worker" },
  ],

  /** Give every test its own session. Session state lives on the server, so a
   * fresh browser context is not fresh state: without this a test would resume
   * the previous one's remembered script, sidebar width and workspace. Seeds
   * `qv_session` but never `qv_tab`, so each page still mints its own tab token
   * and a second tab opened inside a test starts its own session. */
  context: async ({ context, baseURL }, use) => {
    const tab = `e2e-${crypto.randomUUID()}`;
    // `select` with no id always creates a session; `attach` would resume the
    // last named one — the previous test's, once its tab has released.
    const { body } = await api(`${baseURL}/api/sessions/select`, { json: { tab } });
    expect(body.session.ui, "the context fixture resumed a used session").toEqual({});
    // Release it so the page's own tab token can claim it on load.
    await api(`${baseURL}/api/sessions/release`, { json: { tab } });
    await context.addInitScript((sid) => sessionStorage.setItem("qv_session", sid), body.session.id);
    // Tests share the backend, so a form often saves a name an earlier test
    // saved: accept its "Replace…?" confirm. Any other dialog is dismissed, as
    // with no listener at all; a test that set its own handler answers its own.
    context.on("dialog", (d) => {
      if (d.page()?.listenerCount("dialog")) return;
      void (d.message().startsWith("Replace the saved connection") ? d.accept() : d.dismiss());
    });
    // Headless Chromium blurs in software on every frame, which slows each
    // click. Screenshots keep the real look.
    if (process.env.E2E_SHOTS !== "1")
      await context.addInitScript(() => {
        const sheet = new CSSStyleSheet();
        sheet.replaceSync("*, ::before, ::after, ::backdrop { backdrop-filter: none !important; }");
        document.adoptedStyleSheets.push(sheet);
      });
    sessions.set(context, { baseURL: baseURL!, sid: body.session.id });
    await use(context);
  },

  /** `page`, on the Explorer and connected to the seeded DuckDB file. */
  duckPage: async ({ page, seeds }, use) => {
    await connect(page, DUCK, await seeds.duckdb());
    await use(page);
  },

  /** `page`, on the Explorer and connected to Neo4j with the seeded graph. */
  neo4jPage: async ({ page, seeds }, use) => {
    await seeds.graph();
    await connectNeo4j(page);
    await use(page);
  },

  /** Save labeled, numbered screenshots into the test's output directory, so
   * an e2e screenshot report can keep call order. Off unless E2E_SHOTS=1:
   * full-page captures cost CI time nobody looks at. */
  shot: async ({ page }, use, testInfo) => {
    let n = 0;
    await use(async (label) => {
      if (process.env.E2E_SHOTS !== "1") return;
      n += 1;
      const safe = label.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "shot";
      await page.screenshot({ path: testInfo.outputPath(`${String(n).padStart(2, "0")}-${safe}.png`), fullPage: true });
    });
  },
});
