# Hooks — scheduled workspace values

The **Hooks** page (`/hooks`) holds a workspace's hooks: small Python scripts
QueryView runs on a schedule, each setting the
[workspace parameter](./dashboard_authoring.md#workspace-parameters) of its own name. A
hook replaces the cron job of
[Pushing a workspace value](./dashboard_authoring.md#pushing-a-workspace-value). The
page needs no open connection.

## What's on the page

```
+--------------------------------------------------------------+
|Hooks [watchlist v] [Save] [Rename] [Delete] [Export] [Import]|
|                                                              |
|  Every [600] s   Env [WATCH_REGION, WATCH_API_TOKEN]         |
|                                    [Min] [S] [M] [L] [XL]    |
| +----------------------------------------------------------+ |
| | async def hook():                                        | |  <- the script
| |     rows = await query("warehouse", "SELECT name ...")   | |
| |     return ",".join(r[0] for r in rows)                  | |
| +----------------------------------------------------------+ |
|  [▶ Run now]                                                 |
|  alpha,beta                                                  |  <- Run now's value or error
|  Last run 2 min ago:                                         |
|  alpha,beta                                                  |  <- the schedule's last run
+--------------------------------------------------------------+
```

- **hooks, page, url:** the hook shown is in the URL, `/hooks?name=<name>`, so
  a reload or a shared link opens it.
- **hooks, page, copy name:** a copy icon beside the drop-down copies a saved
  hook's name.

## Write a hook

Pick **New hook** in the drop-down and write `async def hook()` returning a
string.

- **hooks, write, run now:** **▶ Run now** shows what the script returns, line
  breaks included, or why it failed, and stores nothing.
- **hooks, write, save:** **Save** asks for a name (letters, digits and `_`),
  and is disabled while **Every** is not a whole number of seconds of at least
  60, or nothing changed since the last save (**Saved**).
- **hooks, schedule:** a saved hook runs within 5 seconds and then every
  **Every** seconds.
- **hooks, value:** the hook's return value becomes `workspace.<name>`, which a
  dashboard shows through the parameter it declares, with no reference to the
  hook.

```yaml
params:
  - { name: workspace.watchlist, kind: text, readonly: true }
```

- **hooks, failure:** a run that fails keeps the last value, and its one-line
  error shows as the page's **Last run**.
- **hooks, failure, stale:** until the next good run, every dashboard that
  declares the parameter says under its box that the value is stale, with the
  error on hover.

The stale line reads `⚠ Last updated 12 min ago; its hook is failing`. A server
restarted since the last good run can't say when that was, so it reads
`⚠ Not updated; its hook is failing`. Fix the hook on the Hooks page of the
same workspace.

- **hooks, rename:** a renamed hook sets the parameter of its new name; the old
  parameter keeps its last value.
- **hooks, delete:** **Delete** removes the hook shown.

In a workspace with a git remote, Save, Rename and Delete each commit, as
[gitsync.md](./gitsync.md#repository-layout) describes. **Export** and
**Import** move a hook as YAML ([export_import.md](./export_import.md)).

## Agent pushes

An agent drafts hooks over MCP, with `run_hook` and `push_hook`.

- **hooks, agent, run:** an agent runs a draft script as **Run now** does.
- **hooks, agent, new:** a push without a name opens `/hooks` on an unsaved new
  hook, which you name on **Save**.
- **hooks, agent, change:** a push naming a saved hook shows it with the
  agent's changes, and **Save** keeps them.
- **hooks, agent, blocked:** a push is refused with `blocked, user editing`
  while you type.

Unlike **Run now**, the agent's run reads a DuckDB or SQLite file only inside the
[agent file paths](./connect.md#agent-file-paths).

Focus in the page holds the [edit lock](./query.md#co-edit--edit-lock). See
[mcp.md](./mcp.md#naming-and-saving).

## The script

```python
import os

async def hook():  # env: [WATCH_API_TOKEN]
    rows = await query("warehouse", "SELECT name FROM watch")
    feed = await fetch("https://api.example.internal/watch",
                       headers={"Authorization": f"Bearer {os.getenv('WATCH_API_TOKEN')}"})
    return ",".join(sorted({r[0] for r in rows} | set(feed["names"])))
```

- **hooks, query:** `await query(connection, query, database=None)` returns rows
  as lists from one read-only statement on a saved connection.
- **hooks, fetch:** `await fetch(url, params=None, headers=None)` sends an HTTP
  GET to a host the operator lists in [`HOOK_FETCH_HOSTS`](./docker.md#hooks),
  and returns parsed JSON or text.
- **hooks, environment:** a script reads an environment variable only when the
  operator lists it in `HOOK_ENV_VARS` and the hook names it in **Env**.
- **hooks, sandbox:** a script opens no file, socket or process.
- **hooks, limits:** a script stops after 10 s of CPU, 64 MB of memory, 100
  calls or 60 s in all.

The rules and limits in full are in [hooks.md](../architecture/hooks.md).
