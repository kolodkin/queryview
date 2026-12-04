# Hooks — design

## Intent

A read-only [workspace parameter](../../user_guide/dashboard.md#workspace-parameters)
is set today only by a script outside QueryView that calls
`PUT /api/workspaces/{name}/values/{param}` from cron. A **hook** moves that
script into QueryView: a small Python function the workspace owns, which
QueryView runs on a schedule in a sandbox and whose return value becomes the
parameter's value. Hooks get a page of their own, handled like dashboards:
written in the browser or pushed by an agent, saved by the user, kept in
workspace git.

## Goals

- A hook is an entity of a workspace beside its dashboards: a name, a script,
  an interval and the environment variables it is given.
- The **Hooks** page (`/hooks`) lists, edits, tries, saves, renames and
  deletes hooks, as the dashboard page does dashboards.
- An agent drafts and tries hooks through MCP tools shaped like the dashboard
  ones, `dir` included; it saves nothing.
- Git sync and YAML export carry hooks.
- The script is `async def hook() -> str`. It reaches the outside only through
  two functions QueryView gives it: `query` (read-only SQL on a saved
  connection) and `fetch` (HTTP GET to a host the operator allows).
- The script can read no file or secret of the server, open no socket and
  start no process, and is stopped when it runs too long or uses too much
  memory.
- It reads an environment variable of the server only when the operator
  allows that variable and the hook itself names it.
- A failed run keeps the last value and tells the user why.

## Non-goals

- A secret store for scripts. A token reaches a script only as an
  environment variable the operator passes through.
- Third-party packages in scripts, and any HTTP method but GET.
- Hooks on the viewer server: it keeps no workspace values, so it skips the
  `hooks/` folder and a workspace parameter keeps showing its `default` there.
- A run history, and `git_history` / `git_restore` for hooks.
- Triggers other than the interval.

## Anti-goals

- Script code that runs in the server's own interpreter, or with any of its
  rights.
- A hook that reaches further than a dashboard already can: its SQL reach is a
  [federated](../../user_guide/dashboard.md#federated-dashboards) dashboard's,
  read-only, minus locked connections.
- A stale, unsaved or broken script that silently overwrites a good value.

## Approaches

Where the script lives:

1. **A hook entity with its own page (picked).** A real `hook.py` in git, one
   place to see every scheduled script of a workspace, and no two can
   disagree about a parameter: the hook's name is the parameter's.
2. **Inline in a dashboard's `params`.** No new entity, but no page to edit
   it on, no draft for an agent to push, and two dashboards could declare
   different scripts for one parameter.

What runs it:

1. **Monty (picked).** [Monty](https://pydantic.dev/docs/monty/)
   (`pydantic-monty`, by Pydantic) is a Python interpreter with no I/O of its
   own, run in its own worker processes.
2. **CPython on WebAssembly (`pysandbox-wasi`).** Full Python. Rejected: one
   author's beta, 63 MB and seven dependencies against 11 MB and none, 62 ms a
   run against 1 ms. It is the fallback if Monty's Python subset proves too
   small.
3. **Deno + Pyodide, a container per run, Landlock.** Rejected: a second
   runtime in the image; the Docker socket or `--privileged`; a wall that
   depends on the host kernel and Docker's seccomp profile.

Monty and `pysandbox-wasi` were tried on one script: each ran it correctly,
stopped an endless loop and a memory bomb at the limit, and blocked reads of
files and environment variables, sockets, subprocesses and `ctypes`.

## Design

```
+-----------------------+          +--------------------------+          +------------------------+
| Browser, agent        |          | QueryView server         |          | Monty worker process   |
|                       |  Save    |                          |  script  |                        |
| /hooks page           |--------->| hooks table              |--------->| async def hook()       |
| push_hook, run_hook   | Run now  | scheduler, 5 s tick      |  calls   |   10 s CPU, 64 MB      |
|                       |--------->| HOOK_ENV_VARS and env    |<---------|   no file, no socket   |
| /dashboard page       |  value   | query(), fetch()         |  value   |   await query(...)     |
|   workspace.watchlist |<---------| workspace_values         |<---------|   return "alpha,beta"  |
+-----------------------+          +--------------------------+          +------------------------+
                                       |              |
                                       v              v
                             saved connections   HOOK_FETCH_HOSTS
                              (read-only SQL)       (HTTP GET)
```

The script runs in a worker process that can only ask the server for a
`query` or a `fetch`; the server makes the call and stores the returned value.

### A hook

| Field | Rule |
|---|---|
| `name` | Letters, digits and `_`; unique in the workspace. The hook sets `workspace.<name>`. |
| `script` | Non-empty text of at most 20,000 characters defining `async def hook()`. |
| `every` | Whole seconds, at least 60. |
| `env` | Optional list of [environment variable](#environment-variables) names. |

```python
async def hook():
    rows = await query("warehouse", "SELECT name FROM watch")
    feed = await fetch("https://api.example.internal/watch")
    return ",".join(sorted({r[0] for r in rows} | set(feed["names"])))
```

A dashboard shows the value through the parameter it already declares, with
no reference to the hook:

```yaml
params:
  - { name: workspace.watchlist, kind: text, readonly: true }
```

A hook whose parameter no dashboard declares still stores its value. A
parameter without `readonly: true` takes typing too, and the last writer wins,
as with the PUT route.

Hooks are rows of a new `hooks` table: `workspace_id`, `name`, `script`,
`every`, `env`, `updated_at`. They follow a renamed workspace and, like
dashboards, keep a workspace from being deleted.

### The Hooks page

`/hooks`, in the corner nav after `/dashboard`. It opens without a
connection: a hook uses none of the session's.

```
+-- /hooks -------------------------------------------------+
| [ watchlist v ] [Save] [Rename] [Delete]                  |
| Every [ 600 ] s   Env [ WATCH_API_TOKEN ]                 |
| +-------------------------------------------------------+ |
| | async def hook():                                     | |  <- script
| |     rows = await query("warehouse", "SELECT ...")     | |
| +-------------------------------------------------------+ |
| [Run now]  alpha,beta                                     |  <- or the error
| Last run 12:04: alpha,beta                                |  <- the schedule's
+-----------------------------------------------------------+
```

- The drop-down lists the workspace's hooks and **New hook**, an unsaved draft
  whose script returns an empty string, every 600 seconds.
- **Save** writes the hook to the store and commits it to
  [workspace git](../../user_guide/gitsync.md); it asks a draft for its name
  and refuses one already taken. It reads **Saved**, disabled, while the page
  shows the store's copy.
- **Rename** and **Delete** are for a saved hook. Rename changes the parameter
  the hook sets and leaves the old parameter's value; Delete asks to confirm
  and leaves the value too.
- **Every** is the interval in seconds; **Env** the hook's `env` names,
  comma-separated.
- **Run now** runs the script as typed, once, with the limits, functions and
  environment rules of a scheduled run, and shows what it returned or why it
  failed. It stores nothing.
- **Last run** is the schedule's latest run of the saved hook: its time, then
  the value stored or the error.
- Focus in the script holds the human edit lock: an agent's push is refused
  with `blocked, user editing`.

The routes mirror the dashboards': list, get, put, rename and delete under
`/api/hooks`, plus `POST /api/hooks/run`, which takes `{script, env}` and
answers `{ok: true, value}` or `{ok: false, message}`.

### Agent tools

The [naming and saving](../../user_guide/mcp.md#naming-and-saving) rule holds
for hooks: the agent drafts and edits, the user names and saves, and no tool
renames or deletes.

- `push_hook(session_id, script?, every?, env?, name?, dir?)` pushes a hook
  **draft**; the browser navigates to `/hooks` and shows it. Without `name`
  the push is an unnamed draft; `name` selects a saved hook to edit and must
  be one `list_hooks` returns. `dir` reads the draft from a folder instead of
  `script`, under the rules of a
  [dashboard's folder](../../user_guide/dashboard.md#pushing-from-a-folder);
  inline `name`, `every` and `env` win over its `meta.yaml`, and `dir` with
  `script` is refused. Returns `{ok, pushed, message}`.
- `run_hook(session_id, script?, env?, dir?)` runs a draft once, as **Run
  now** does, returning `{ok, value}` or `{ok: false, message}` to the agent.
  Nothing is stored and nothing reaches the browser.
- `list_hooks()` returns `{hooks: [{name, every, updated_at}]}`.

```
push_hook(session_id, dir="/tmp/agent-scratch/watchlist")

watchlist/
  hook.py
  meta.yaml        optional: name, every, env
```

### Git and export

```
hooks/{name}/hook.py      # the script, verbatim
hooks/{name}/meta.yaml    # every, env
```

The folder is the hook's name; a `name` key in `meta.yaml` is ignored, as for
a dashboard. A folder missing either file is skipped by a sync. Save commits a
hook, Delete removes its folder, and a merge-in or restore reads hooks beside
dashboards.

A YAML export gains `kind: hook` (`name`, `script`, `every`, `env`), and a
`kind: workspace` file a `hooks` list. Import overwrites hooks of the same
name, after checking the whole file.

### The scheduler

One task, started in the app's `lifespan`, wakes every 5 seconds. Each tick it
reads the saved hooks of every workspace and runs those that are due. Nothing
hooks into save, sync or delete: the next tick sees the change.

- A hook is due when it has never run in this process, when it was saved since
  its last run, or when `every` seconds have passed.
- Due hooks run one after another, so a hook never overlaps itself.
- A draft never runs on the schedule.
- What ran last, when, and how it ended is kept in memory. A restart runs
  everything once.

### The sandbox

Each run starts a Monty worker process of its own (about 4 ms), feeds it the
script followed by `await hook()`, and ends it with the run. The schedule runs
due hooks one after another; **Run now** and `run_hook` each start their own.

| Limit | Value | Enforced by |
|---|---|---|
| Script CPU time | 10 s | Monty `max_feed_duration_secs` |
| Memory | 64 MB | Monty `max_memory` |
| Host calls | 100 | Monty `max_suspensions` |
| Whole run, waits included | 60 s | `asyncio.wait_for` around the run |

The session is given no mount and no inputs, and its only `os` handler is the
environment below, so `open` finds no file. `print` output is dropped.

### Environment variables

A script reads a variable of the server only when two lists both name it:

- **`HOOK_ENV_VARS`**, set by the operator: the variables any hook on this
  server may be given (comma-separated names, no patterns).
- **`env`** of the hook: the ones this script is given.

```sh
HOOK_ENV_VARS=WATCH_REGION,WATCH_API_TOKEN
```

```python
import os

async def hook():  # env: [WATCH_API_TOKEN]
    token = os.getenv("WATCH_API_TOKEN")
    feed = await fetch("https://api.example.internal/watch", headers={"Authorization": f"Bearer {token}"})
    return ",".join(feed["names"])
```

Each run gets an environment of its own holding the variables its `env`
names, read from the server's environment when the run starts. Here the
script reads `WATCH_API_TOKEN`; `WATCH_REGION` reads as unset, like every
other variable the server holds.

- Without `env`, the environment is empty: `os.getenv` returns `None` and
  `os.environ` is `{}`.
- A name in `env` that `HOOK_ENV_VARS` does not list fails the run before the
  script starts: `WATCH_DB_PASSWORD is not in HOOK_ENV_VARS`. The check is
  made at each run, not on save: the setting differs per server, and a hook
  arrives by git sync too.
- A name both lists hold but the server does not set reads as unset.

**Why two lists:** only the operator knows what the server's environment
holds, so the operator sets the ceiling; `env` then keeps each script to the
variables it needs.

`env` is not a wall against a script's author, who can edit it up to the
operator's list, and `run_hook` puts an agent in the author's place. A
variable in `HOOK_ENV_VARS` is therefore no secret from them: a script can
return it as the parameter's value, where every dashboard viewer sees it, or
send it to a host in `HOOK_FETCH_HOSTS`. List a token there only when everyone
who can save a hook, push to the workspace's remote or drive an agent may
know it.

### What a script can call

- `await query(connection, sql, database=None)` returns the rows as lists. It
  runs one statement through the driver's read-only `run_sql`, at most 1,000
  rows, on the saved connection of that name. A locked connection is refused
  (`connection "warehouse" is locked`): a scheduled run has no tab to unlock
  it from, and **Run now** follows the same rule so that it predicts the
  schedule.
- `await fetch(url, params=None, headers=None)` sends a GET with `httpx` and
  returns the parsed body when it is JSON, else its text. The URL's host must
  be listed in the `HOOK_FETCH_HOSTS` environment variable (comma-separated
  host names); unset, every `fetch` is refused. Redirects are not followed,
  the body is capped at 1 MB and the request at 10 s.

Both are plain coroutines in a new `backend/queryview/hook_run.py`; the script
never holds a connection config or an HTTP client.

### The value

`hook()` must return a string that passes the checks of the PUT route: at most
`MAX_TEXT_PARAM` characters and `sendable`. Those checks move into one helper
both use. A good value from a scheduled run goes to `workspaces.store_value`.

### Errors

A scheduled run that raises, times out or returns something else stores
nothing. Its message, one line, shows as the page's **Last run** and travels
with the resolved parameter as `hook_error`, which the dashboard shows under
the parameter's box. The next good run clears it.

### Dependency

`pydantic-monty==1.7.0`, pinned exactly: its docs describe the repository, not
the release (`super()`, generators and `io` are documented but absent in
1.7.0). It has wheels for Linux, macOS and Windows and needs Python 3.11, as
QueryView does.

### Docs

- `user_guide/hooks.md` (new, joins `README.md`): the page, the script, the
  two functions, the environment lists.
- `user_guide/dashboard.md`: "Pushing a workspace value" links to hooks, and
  the error line under a workspace parameter.
- `user_guide/queryview.md`: `/hooks` in the nav. `user_guide/mcp.md`: hooks
  under "Naming and saving". `user_guide/gitsync.md` and
  `user_guide/export-import.md`: the layout and the file format.
- `user_guide/docker.md`: `HOOK_FETCH_HOSTS` and `HOOK_ENV_VARS`.
  `user_guide/viewer_server.md`: one line, hooks do not run there.
- `architecture/api.md`, `architecture/mcp.md`, `architecture/storage.md`: the
  routes and `hook_error`, the three tools, the `hooks` table.
- `designs/hooks.md` (new, joins `CONTRIBUTING.md`): scheduler, sandbox, and
  why Monty.
- The agent's skill, `backend/queryview/skills/queryview/SKILL.md`: the hook
  workflow.

### Tests

- **Acceptance** (`e2e/hooks.spec.ts`, new): a hook written on the page, tried
  with **Run now** and saved shows its value in a dashboard's workspace
  parameter; a failing hook shows its error on both; Rename and Delete; an
  agent's push lands on the page as a draft.
- **System** (naming `architecture/` IDs): the `/api/hooks` routes; the three
  MCP tools, `dir` and the refusals included; a workspace holding a hook is
  not deleted.
- **Integration** (`backend/queryview/test_hooks.py`, naming `designs/hooks`
  IDs): a re-saved hook runs on the next tick and a draft never does; the
  server's files, sockets and subprocesses are out of reach; a variable both
  lists name is read, and one `env` leaves out, or names without
  `HOOK_ENV_VARS` allowing it, is not, by `os.getenv`, `os.environ` and
  `/proc/self/environ`; an endless loop and a memory bomb stop at the limit;
  `fetch` refuses an unlisted host and a redirect; `query` refuses a locked
  connection and a write; a non-string or oversized return stores nothing.
- **Git and export:** a saved hook round-trips through a sync and through a
  YAML export; the viewer server serves a repo that holds `hooks/`.

## Calls made while writing this up

- **A hook's name is its parameter's name.** One hook sets one parameter, and
  two hooks cannot fight over one. A `param` field would allow a free name at
  the price of a conflict rule.
- **The function is `hook()`**, and the settings are `HOOK_ENV_VARS` and
  `HOOK_FETCH_HOSTS`, after the page's name.
- **Run now and `run_hook` store nothing**: a script being written must not
  overwrite a value dashboards are reading.
- **No off switch.** A hook's SQL reach is what a federated dashboard already
  has, and `fetch` and the environment are closed until the operator lists
  hosts and names.
- **Run status in memory, not in the database:** a restart runs everything
  again anyway.
- **No hook editor inside the dashboard's Edit queries popup:** the Hooks page
  replaces it.

## Left to the builder

- A session-less lookup of a saved connection in `connect.py`
  (`connection_target` needs a session id).
- How much of the dashboards' store, routes, draft push and git-sync code
  hooks can share instead of copying.
- What an older QueryView does with a `hooks/` folder on a shared remote: it
  must leave the folder alone on its own sync.
- Whether to turn on Monty's type checking on save, so an unsupported API is
  reported before the first run.
- Where the two settings are parsed and how a host with a port matches.
