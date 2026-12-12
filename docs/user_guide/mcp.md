# MCP server

Let an AI agent query your databases and drive your open tab. QueryView serves
an MCP server (Streamable HTTP) at `http://localhost:8000/mcp/`, inside the
same process, so there is nothing extra to start. Sessions and agent tabs are
in [session.md](./session.md); what an agent can build is in
[dashboard.md](./dashboard.md).

## Connect your agent

Register the server once with your agent:

```bash
claude mcp add --scope user --transport http queryview http://localhost:8000/mcp/
```

- **Match the port:** `--port 9000` or `docker run -p 127.0.0.1:9000:8000`
  means `http://localhost:9000/mcp/`.
- **Start QueryView first:** a client that finds nothing listening stays failed
  until you reconnect it.
- **Keep the trailing slash:** `/mcp` works too, but costs a redirect per call.
- **Localhost only:** `/mcp/` has no auth and can query every connection and
  rewrite workspace git state. Don't expose the port.
- **A login without file privileges:** give the connections an agent uses one;
  see [scripts.md](./scripts.md#file-writes).

## Let an agent drive the tab

<!-- req: agent-drives -->
You can have an agent run a query in your open tab over MCP.

- Once you allow remote control, a script the agent sends appears in the
  tab and runs there.
- While you are typing, the agent's script is refused and your text
  kept.
- Once you withdraw remote control, the agent can no longer reach the
  tab.

## Let the agent open its own tabs

<!-- req: tabs -->
An agent works in browser tabs of its own, one per task, and leaves your
sessions alone unless you hand it an id. One call opens a tab and fills it:
`new_script`, `new_dashboard`, `new_hook` and `new_explorer` create a
[tab session](./session.md#tabs) named `session_name`, on their `connection`
and `database` when given, and push into it as `push_script`,
`push_dashboard`, `push_hook` and `open_explorer` would; `new_connection`
opens one on a connection the agent adds. The reply carries the tab's
`session_id` and `url`, `<origin>/?session=<id>`. The agent opens the link in
your browser (`open` on macOS, `xdg-open` on Linux) or gives it to you; the tab
lists as **Agent › orders**, arms itself on load, and is gone once closed.
Later pushes go to its `session_id`; a push made before the link is opened
waits for it, a minute at most, and every reply about a tab carries its
`session_id` and `url`.

<!-- req: no-switch -->
The agent never switches the connection or database of your sessions. It
switches only its own tabs, by giving a push `connection` or `database` with
the tab's `session_id`; a tab you pin with a name is yours, and a push naming
another connection on it is refused. To read another
connection it names it in `run_sql`, `run_script` or `run_dashboard`, which
leave every session as it is.

## Arming a session

<!-- req: arming -->
Remote control is **opt-in**, per browser session, and off by default. Once a
database is selected, an **agent icon** sits next to the connection status pill.
Click it: the session arms, the icon lights up, and a toast confirms **Agent
access enabled (prompt copied to clipboard)**. The prompt names this session's
**id**, e.g.:

> Use the queryview mcp to connect to session "a1b2c3" (Session 1)

Where the browser blocks the clipboard (plain `http` on another host), the
toast shows the prompt instead, to copy by hand. If the server cannot be
reached, the toast says **Agent access failed** and the session stays unarmed.

Clicking the icon again (or closing the tab) disarms the session immediately,
with the toast **Agent access disabled** — pushes to its id are then reported
as not delivered.

<!-- req: toast -->
A toast sits in the bottom-right corner and is gone after 3 seconds; its **✕**
closes it sooner, and the pointer over it holds it open.

Without a copied id the agent works in a [tab](#let-the-agent-open-its-own-tabs)
of its own. How a push travels to the tab is in
[architecture/mcp.md](../architecture/mcp.md#the-agent-channel).

## What the agent knows and can do

The server publishes one skill over the MCP Skills extension,
`skill://queryview/SKILL.md` ([source](../../backend/queryview/skills/queryview/SKILL.md)):
the default workflow for tabs, connections, SQL and dashboards. Naming a tool
overrides it. The tools themselves are listed in
[architecture/mcp.md](../architecture/mcp.md#tools).

## Naming and saving

The agent drafts and edits; you name and save. No tool saves.

- **New work is unnamed.** The agent pushes a draft. You name it at the
  prompt of the dashboard's **Save**, which refuses a name already taken.
- **The agent edits a saved dashboard by its name**, and only a saved one.
- **A push persists nothing.** Your **Save** does.
- **Hooks follow the same rule:** `push_hook` drafts, the
  [Hooks page](./hooks.md)'s **Save** saves.
- **Scripts too:** `push_script` lands on the scratchpad, the
  [Scripts page](./scripts.md#save-a-script)'s **Save** saves.
- **No tool renames or deletes.** The store's names are yours: **Rename**
  and **Delete** live on the dashboard, Hooks and Scripts pages. An agent asked to rename
  says so; pushing the same dashboard under a new name is not a rename.

## Related docs

- [session.md](./session.md) — sessions and agent tabs.
- [dashboard.md](./dashboard.md) — how agents author dashboards.
- [query.md](./query.md) — querying: pagination, the results grid, CSV.
- [docker.md](./docker.md) — port mapping when running the container.
- [architecture/mcp.md](../architecture/mcp.md) — the tools and what a locked connection refuses.
