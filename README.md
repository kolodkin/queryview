# QueryView

A local SQL workbench for **ClickHouse**, **Postgres**, **MySQL**, **DuckDB** and **SQLite**,
with Cypher for **Neo4j** — and a
place to let an AI agent do the querying for you.

Ask an agent over the built-in MCP server, or click through yourself: run SQL
and scripts, browse tables, build live dashboards. Saved work lives in
workspaces that back up to git.

QueryView is a **single-user tool that runs on your own machine**. It has no
login and assumes it is reachable only from localhost — don't expose its port.

**Give QueryView only read-only, least-privilege database credentials — never
production write credentials.** It is an agent-driven analytic tool, and the
agent can run any statement the credentials allow, writes included; see
[creds.md](docs/user_guide/creds.md).

## Quick start

```bash
uvx queryview
```

`--port` (or the `PORT` env var) picks the listen port, default 8000: `uvx queryview --port 9000`.
A `.env` file in the folder you start it from sets env vars the shell leaves unset.

Then follow one of three startup guides, each ending on a saved dashboard:

### 1 · Basic

No agent involved.

1. Open http://localhost:8000 and create a connection on the **Connect** page:
   [connect.md](docs/user_guide/connect.md).
2. Pick a database, and browse its tables in the **Explorer**:
   [explorer.md](docs/user_guide/explorer.md).
3. Run SQL in **Scripts**: [scripts.md](docs/user_guide/scripts.md).
4. Paste its `SELECT` into a **New query** on **Dashboards**, then **Save** it
   by name: [dashboard.md](docs/user_guide/dashboard.md).

### 2 · Agent dashboard via MCP

You connect; the agent works in your tab.

1. Register the MCP server with Claude Code, once:

   ```bash
   claude mcp add --scope user --transport http queryview http://localhost:8000/mcp/
   ```

   `--scope user` makes the one local server available in every project.
2. Connect and pick a database, as in guide 1.
3. Click the **agent icon** beside the connection pill: the session opens to
   your agent and a prompt naming it is copied.
4. Paste the prompt and ask: *build a dashboard of daily signups and revenue*.
   The draft appears in your tab; **Save** names it.
5. Ask for more in the same tab: *open the orders table*, *write a script
   that…*.

### 3 · The agent's own tab

The agent does it all; you watch.

1. Register the MCP server, as in guide 2.
2. Ask: *Use queryview to connect to Postgres on db.example.internal as the
   readonly user and build a dashboard of daily signups*.
3. The agent opens a tab of its own, connects, queries and drafts the
   dashboard there; **Save** is still yours.

[mcp.md](docs/user_guide/mcp.md) covers both agent guides.

Prefer Docker? See [docker.md](docs/user_guide/docker.md).

## What you can do

Ask your agent ([MCP usage](docs/user_guide/mcp.md)) — it drives the page for you in your open tab at
http://localhost:8000. Or do it by hand on that page:

| Ask your agent | Or open this page | What happens |
|---|---|---|
| *Use queryview to add a Postgres connection to db.example.internal:5432 as readonly user* | **Connect** → *New connection* card | Create a ClickHouse, Postgres, MySQL, Neo4j, DuckDB or SQLite connection — host, port and credentials, or a file path for DuckDB and SQLite. Passwords are encrypted at rest. |
| *Use queryview to switch to the sales_reporting database* | **Connect** → a saved card | Open a saved connection and pick a database — that opens the explorer. The last one reconnects automatically next time. |
| *Use queryview to show me the top 10 customers by revenue this month, revenue in bold and each name linked to its CRM page* | **Dashboards** | Run SQL: paginated results, column picker, per-column cell design, download the page as CSV; save it as a dashboard. |
| *Use queryview to create a staging table and copy last week's orders into it* | **Scripts** | A flat SQL scratchpad: run the statement under the cursor or the whole `;`-separated script as written — writes and DDL included, stopping at the first error — see the last statement's rows; save it by name to open again later. |
| *Use queryview to open the orders table in the explorer* | **Explorer** | Browse tables without typing SQL — a sidebar of tables with row/size estimates, click to page through rows. |
| *Use queryview to build a dashboard of daily signups and revenue for the last 30 days* | **Dashboards** | Open a saved dashboard: an HTML layout that re-runs its queries against live data every time you open it. |

Beyond those pages:

- **Workspaces** group your saved dashboards, and each can sync to
  its own git remote for backup, history and restore —
  [workspace.md](docs/user_guide/workspace.md), [gitsync.md](docs/user_guide/gitsync.md).
- **YAML export/import** moves a single query, a dashboard, or a whole
  workspace between instances with no git involved —
  [export-import.md](docs/user_guide/export-import.md).
- **MCP** lets an agent query your databases and author dashboards — see
  [mcp.md](docs/user_guide/mcp.md).

## Where your data lives

All state lives in one data directory, `~/.queryview` on every OS, relocated
with `DATA_DIR`. Inside are the SQLite store `db.sqlite`, the local
password-encryption key `encryption.key`, and the workspace git-sync clones
under `gitsync/`. Back that directory up — or give each workspace a git remote
and let [git sync](docs/user_guide/gitsync.md) do it.

## Documentation

The user guide:

- [queryview.md](docs/user_guide/queryview.md) — the Connect page, the app's pages and its design principles.
- [connect.md](docs/user_guide/connect.md) — connections, drivers, locking and reconnecting.
- [creds.md](docs/user_guide/creds.md) — how connection credentials are stored and protected.
- [session.md](docs/user_guide/session.md) — sessions: what a tab remembers, refresh and
  new-tab behaviour, the session switcher.
- [query.md](docs/user_guide/query.md) — querying: pagination, the results grid, CSV.
- [scripts.md](docs/user_guide/scripts.md) — the SQL scratchpad: scripts run as written.
- [explorer.md](docs/user_guide/explorer.md) — the table navigator.
- [graph.md](docs/user_guide/graph.md) — Neo4j graph results and travelling the graph.
- [dashboard.md](docs/user_guide/dashboard.md) — dashboards and how agents author them.
- [hooks.md](docs/user_guide/hooks.md) — scripts that set a workspace parameter on a schedule.
- [workspace.md](docs/user_guide/workspace.md) — workspaces.
- [gitsync.md](docs/user_guide/gitsync.md) — git backup, history and restore.
- [export-import.md](docs/user_guide/export-import.md) — YAML export and import.
- [mcp.md](docs/user_guide/mcp.md) — connecting an agent, arming a session, and who names and saves.
- [viewer_server.md](docs/user_guide/viewer_server.md) — the display-only viewer server.
- [docker.md](docs/user_guide/docker.md) — running the container image and persisting its state.
- [viewer_server_docker.md](docs/user_guide/viewer_server_docker.md) — running the viewer server from the image.

## Contributing

Development setup, tests and the release process are in
[CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE).
