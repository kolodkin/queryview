# Hooks — scheduled workspace values

The **Hooks** page (`/hooks`) holds a workspace's hooks: small Python scripts
QueryView runs on a schedule, each setting the
[workspace parameter](./dashboard.md#workspace-parameters) of its own name. A
hook replaces the cron job of
[Pushing a workspace value](./dashboard.md#pushing-a-workspace-value). The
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

<!-- req: hook-url -->
The hook shown is in the URL, `/hooks?name=<name>`, so a reload or a shared
link opens it.

<!-- req: copy-name -->
A saved hook shows a copy icon beside the drop-down that copies its name.

## Write a hook

<!-- req: write-hook -->
Pick **New hook** in the drop-down, write `async def hook()` returning a
string, and press **▶ Run now** to see what it returns, line breaks included,
or why it failed; Run now stores nothing. **Save** asks for a name (letters,
digits and `_`) and is disabled while **Every** is not a whole number of
seconds of at least 60, or nothing changed since the last save (**Saved**).

<!-- req: hook-value -->
Once saved, the hook runs within 5 seconds and then every **Every** seconds,
and its return value becomes `workspace.<name>`. A dashboard shows it through
the parameter it declares, with no reference to the hook:

```yaml
params:
  - { name: workspace.watchlist, kind: text, readonly: true }
```

<!-- req: hook-failure -->
A run that fails keeps the last value. Its one-line error shows as the page's
**Last run**. On every dashboard that declares the parameter, a line under its
box says the value is stale, `⚠ Last updated 12 min ago; its hook is failing`,
until the next good run. Hover it for the error; fix the hook on the Hooks
page of the same workspace. A server restarted since the last good run can't say when that was:
the line reads `⚠ Not updated; its hook is failing`.

<!-- req: rename-delete -->
**Rename** and **Delete** act on the hook shown. A renamed hook sets the
parameter of its new name; the old parameter keeps its last value. In a
workspace with a git remote, Save, Rename and Delete each commit, as
[gitsync.md](./gitsync.md#repository-layout) describes. **Export** and
**Import** move a hook as YAML ([export-import.md](./export-import.md)).

## Agent pushes

<!-- req: agent-push -->
An agent drafts hooks over MCP: `run_hook` runs a script for it as **Run
now** does, and `push_hook` opens `/hooks` on its draft, unsaved. A push
without a name is a new hook you name on **Save**; a push naming a saved hook
shows it with the agent's changes, and **Save** keeps them. Focus in the page
holds the [edit lock](./query.md#co-edit--edit-lock), so a push is refused
with `blocked, user editing` while you type. See [mcp.md](./mcp.md#naming-and-saving).

## The script

```python
import os

async def hook():  # env: [WATCH_API_TOKEN]
    rows = await query("warehouse", "SELECT name FROM watch")
    feed = await fetch("https://api.example.internal/watch",
                       headers={"Authorization": f"Bearer {os.getenv('WATCH_API_TOKEN')}"})
    return ",".join(sorted({r[0] for r in rows} | set(feed["names"])))
```

- `await query(connection, sql, database=None)`: rows as lists from one
  read-only statement on a saved connection, at most 1,000; a locked
  connection is refused.
- `await fetch(url, params=None, headers=None)`: an HTTP GET to a host the
  operator lists in `HOOK_FETCH_HOSTS`, returning parsed JSON or text.
- A script reads an environment variable only when the operator lists it in
  `HOOK_ENV_VARS` and the hook names it in **Env**.
- It opens no file, socket or process, and stops after 10 s of CPU, 64 MB of
  memory, 100 calls or 60 s in all.

The rules and limits in full are in [hooks.md](../architecture/hooks.md).

## Related docs

- [dashboard.md](./dashboard.md#workspace-parameters) — the workspace parameters a hook sets.
- [hooks.md](../architecture/hooks.md) — the schedule, the sandbox, and what a script can call.
- [docker.md](./docker.md#hooks) — `HOOK_ENV_VARS` and `HOOK_FETCH_HOSTS`.
- [api.md](../architecture/api.md#hooks) — the `/api/hooks` routes.
- [gitsync.md](./gitsync.md#repository-layout) — hooks in a workspace's git repo.
