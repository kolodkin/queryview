# MCP server

Let an AI agent query your databases and drive your open tab. QueryView serves
an MCP server (Streamable HTTP) at `http://localhost:8312/mcp/`, inside the
same process, so there is nothing extra to start. Sessions and agent tabs are
in [session.md](./session.md); what an agent can build is in
[dashboard_authoring.md](./dashboard_authoring.md).

## Connect your agent

Register the server once with your agent:

```bash
claude mcp add --scope user --transport http queryview http://localhost:8312/mcp/
```

- **Match the port:** `--port 9000` or `docker run -p 127.0.0.1:9000:8312`
  means `http://localhost:9000/mcp/`.
- **Start QueryView first:** a client that finds nothing listening stays failed
  until you reconnect it.
- **Keep the trailing slash:** `/mcp` works too, but costs a redirect per call.
- **Localhost only:** `/mcp/` has no auth and can query every connection and
  rewrite workspace git state. Don't expose the port.
- **A login without file privileges:** give the connections an agent uses one;
  see [scripts.md](./scripts.md#file-writes).

## Let an agent drive the tab

[Arm](#arming-a-session) your session and hand the agent its id: what the agent
pushes then shows in your tab. A [script](./scripts.md) it sends can run there, a
[dashboard](./dashboard_authoring.md) or a [hook](./hooks.md) shows as a draft, and
the [Explorer](./explorer.md#opened-by-an-agent) opens on a table, or on the graph of
one of its rows. While you type, its pushes are
[refused](./query.md#co-edit--edit-lock).

## Let the agent open its own tabs

An agent works in browser tabs of its own, one per task, and leaves your
sessions alone unless you hand it an id. `new_script`, `new_dashboard`, `new_hook`
and `new_explorer` each open one:

- One call of these tools creates a [session](./session.md#tabs) of the agent's own on
  the `connection` and `database` it names, and fills it as the matching push tool
  would. <!-- req: mcp, tab, opens -->
- The reply to a `new_*` call carries the tab's `session_id` and its link,
  `<origin>/?session=<id>`; opening it shows the tab, armed, with the work in it.
  <!-- req: mcp, tab, link -->
- An agent's tab lists as **Agent › orders**, after its `session_name`.
  <!-- req: mcp, tab, named -->
- A later push to an agent tab's `session_id` lands in the open tab, and your own tab is
  untouched. <!-- req: mcp, tab, later push -->
- The agent never switches the connection or database of a session, yours or its own: a
  run that names another connection reads there and leaves the session as it is.
  <!-- req: mcp, session, never switched -->

The agent opens the link in your browser (`open` on macOS, `xdg-open` on Linux) or
gives it to you. A push made before that waits for it, a minute at most, and the tab
is gone once closed. For another connection the agent opens another tab. A
[connection the agent added](./connect.md#session-connections) works here too.

## Show a result in the chat

An agent that can run commands and show a page, for example as an artifact, needs no tab:
[`queryview render`](./render.md) writes a query's results to one HTML file.

## Arming a session

Remote control is **opt-in**, per browser session, and off by default. Once a
database is selected, an **agent icon** sits next to the connection status pill.

- Clicking the agent icon arms the session and copies a prompt naming the session's
  **id**, with the toast **Agent access enabled (prompt copied to clipboard)**.
  <!-- req: mcp, arm, prompt -->
- Where the browser blocks the clipboard (plain `http` on another host), the toast shows
  the prompt instead, to copy by hand. <!-- req: mcp, arm, blocked clipboard -->
- When the server cannot be reached the toast says **Agent access failed** and the
  session stays unarmed. <!-- req: mcp, arm, failed -->
- Clicking the agent icon again, or closing the tab, disarms the session with the toast
  **Agent access disabled**, and pushes to its id are then reported as not delivered.
  <!-- req: mcp, arm, disarm -->

The prompt reads:

> Use the queryview mcp to connect to session "a1b2c3" (Session 1)

A toast sits in the bottom-right corner:

- A toast goes after 3 seconds. <!-- req: mcp, toast, gone -->
- The pointer over a toast holds it open. <!-- req: mcp, toast, held -->
- A toast's **✕** closes it sooner. <!-- req: mcp, toast, close -->

Without a copied id the agent works in a [tab](#let-the-agent-open-its-own-tabs)
of its own. How a push travels to the tab is in
[specs/mcp.md](../specs/mcp.md#the-agent-channel).

## What the agent knows and can do

The server publishes one skill over the MCP Skills extension,
`skill://queryview/SKILL.md` ([source](../../backend/queryview/skills/queryview/SKILL.md)):
the default workflow for tabs, connections, SQL and dashboards. Naming a tool
overrides it. The tools themselves are listed in
[specs/mcp.md](../specs/mcp.md#tools).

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
