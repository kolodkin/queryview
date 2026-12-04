# Pull scripts for workspace parameters — design

## Intent

A read-only [workspace parameter](../../user_guide/dashboard.md#workspace-parameters)
is set today only by a script outside QueryView that calls
`PUT /api/workspaces/{name}/values/{param}` from cron. This design moves that
script into the dashboard: a small Python function, declared beside the
parameter, that QueryView runs on a schedule in a sandbox and whose return
value becomes the parameter's value.

## Goals

- A `pull` block on a read-only workspace parameter holds the script and its
  interval. It is synced, exported and pushed by an agent exactly as the rest
  of the dashboard's `params`.
- A user writes, tries and saves the script in the browser, in the dashboard's
  **Edit queries** popup.
- The script is `async def pull() -> str`. It reaches the outside only through
  two functions QueryView gives it: `query` (read-only SQL on a saved
  connection) and `fetch` (HTTP GET to a host the operator allows).
- The script can read no file or secret of the server, open no socket and
  start no process, and is stopped when it runs too long or uses too much
  memory.
- It reads an environment variable of the server only when the operator
  allows that variable and the pull itself names it.
- A failed pull keeps the last value and tells the user why.

## Non-goals

- A secret store for scripts. A token reaches a script only as an
  environment variable the operator passes through.
- Third-party packages in scripts, and any HTTP method but GET.
- Pulls on the viewer server: it keeps no workspace values, so the box keeps
  showing the `default` there.
- A page listing every pull of a workspace, and a pull history.
- A browser editor for the other `params` declarations.

## Anti-goals

- Script code that runs in the server's own interpreter, or with any of its
  rights.
- A pull that reaches further than a dashboard already can: its SQL reach is a
  [federated](../../user_guide/dashboard.md#federated-dashboards) dashboard's,
  read-only, minus locked connections.
- A stale or broken script that silently overwrites a good value.

## Approaches

1. **Inline in `params`, run by Monty (picked).** The script is a text field
   of the parameter's declaration, so the existing stores, validation, git
   sync (`meta.yaml`), export and agent push carry it with no new entity.
   [Monty](https://pydantic.dev/docs/monty/) (`pydantic-monty`, by Pydantic)
   is a Python interpreter with no I/O of its own, run in its own worker
   processes.
2. **A `pulls/<name>/pull.py` entity per workspace.** A real `.py` file, and
   no two dashboards can disagree. Rejected for now: a new table, store, sync
   mapping, export shape, agent tool and page, for the same behavior.
3. **CPython on WebAssembly (`pysandbox-wasi`).** Full Python. Rejected: one
   author's beta, 63 MB and seven dependencies against 11 MB and none, 62 ms a
   run against 1 ms. It is the fallback if Monty's Python subset proves too
   small.
4. **Deno + Pyodide, a container per run, Landlock.** Rejected: a second
   runtime in the image; the Docker socket or `--privileged`; a wall that
   depends on the host kernel and Docker's seccomp profile.

Both 1 and 3 were tried on one script: each ran it correctly, stopped an
endless loop and a memory bomb at the limit, and blocked reads of files and
environment variables, sockets, subprocesses and `ctypes`.

## Design

### The declaration

```yaml
params:
  - name: workspace.watchlist
    kind: text
    readonly: true
    pull:
      every: 600
      script: |
        async def pull():
            rows = await query("warehouse", "SELECT name FROM watch")
            feed = await fetch("https://api.example.internal/watch")
            return ",".join(sorted({r[0] for r in rows} | set(feed["names"])))
```

- `pull` is allowed only on a workspace parameter with `readonly: true`:
  typing and a pull would overwrite each other.
- `every` is whole seconds, at least 60. `script` is non-empty text of at most
  20,000 characters. `env`, optional, is a list of
  [environment variable](#environment-variables) names.
- A broken declaration is refused where a dashboard is saved and dropped with
  its parameter where one is read, like every other `params` fault.
- An install without this feature ignores `pull` and shows the stored value:
  both parsers skip keys they do not know.

### The scheduler

One task, started in the app's `lifespan`, wakes every 5 seconds. Each tick it
reads every dashboard's `params`, collects the `pull` blocks per workspace and
parameter name, and runs those that are due. Nothing hooks into save, sync or
delete: the next tick sees the change.

- A declaration is due when it has never run in this process, when its text
  changed since its last run, or when `every` seconds have passed.
- A pull that is still running is not started again.
- Dashboards of one workspace that declare different `pull` blocks for the
  same name are a conflict: none runs, and each shows
  `pull declared differently on <a> and <b>`. Identical blocks are one pull.
- What ran last, and when, is kept in memory. A restart pulls everything once.

### The sandbox

The app owns one `AsyncMonty` pool of at most two worker processes. A pull
checks out a session, feeds it the script followed by `await pull()`, and
discards the session.

| Limit | Value | Enforced by |
|---|---|---|
| Script CPU time | 10 s | Monty `max_feed_duration_secs` |
| Memory | 64 MB | Monty `max_memory` |
| Host calls | 100 | Monty `max_suspensions` |
| Whole pull, waits included | 60 s | `asyncio.wait_for` around the run |

The session is given no mount and no inputs, and its only `os` handler is the
environment below, so `open` finds no file. `print` output is dropped.

### Environment variables

A script reads a variable of the server only when two lists both name it:

- **`PULL_ENV_VARS`**, set by the operator: the variables any script on this
  server may be given (comma-separated names, no patterns).
- **`env`** in the `pull` block: the ones this script is given.

```sh
PULL_ENV_VARS=WATCH_REGION,WATCH_API_TOKEN
```

```yaml
pull:
  every: 600
  env: [WATCH_API_TOKEN]
  script: |
    import os

    async def pull():
        token = os.getenv("WATCH_API_TOKEN")
        feed = await fetch("https://api.example.internal/watch", headers={"Authorization": f"Bearer {token}"})
        return ",".join(feed["names"])
```

Each pull gets an environment of its own holding the variables its `env`
names, read from the server's environment when the pull starts. Here the
script reads `WATCH_API_TOKEN`; `WATCH_REGION` reads as unset, like every
other variable the server holds.

- Without `env`, the environment is empty: `os.getenv` returns `None` and
  `os.environ` is `{}`.
- A name in `env` that `PULL_ENV_VARS` does not list fails the pull before the
  script runs: `WATCH_DB_PASSWORD is not in PULL_ENV_VARS`. The check is made
  at each pull, not on save: the setting differs per server, and a dashboard
  arrives by git sync too.
- A name both lists hold but the server does not set reads as unset.

**Why two lists:** only the operator knows what the server's environment
holds, so the operator sets the ceiling; `env` then keeps each script to the
variables it needs.

`env` is not a wall against a script's author, who can edit it up to the
operator's list. A variable in `PULL_ENV_VARS` is therefore no secret from
script authors: a script can return it as the parameter's value, where every
dashboard viewer sees it, or send it to a host in `PULL_FETCH_HOSTS`. List a
token there only when everyone who can save a dashboard, push to the
workspace's remote or drive an agent may know it.

### The browser editor

The [SQL panel](../../user_guide/dashboard.md#the-sql-panel)'s drop-down lists
the dashboard's queries, then its pulls, then **New pull...**. Picking a pull
swaps the SQL for its script:

```
+- SQL panel (Edit queries popup) --------------------------+
| [ pull: workspace.watchlist v ] [Min][S][M][L][XL][Close] |
| Every [ 600 ] s   Env [ WATCH_API_TOKEN ]                 |
| +-------------------------------------------------------+ |
| | async def pull():                                     | |  <- script
| |     rows = await query("warehouse", "SELECT ...")     | |
| +-------------------------------------------------------+ |
| [Run now] [Remove pull]                                   |
| alpha,beta                                                |  <- returned text, or the error
+-----------------------------------------------------------+
```

- **Every** is the interval in seconds; **Env** the script's `env` names,
  comma-separated.
- **Run now** runs the script as typed, once, in the sandbox, with the limits,
  functions and environment rules of a scheduled pull, and shows what it
  returned or why it failed. It stores nothing: the parameter keeps its value.
- **New pull...** asks for the name after `workspace.` and opens a script that
  returns an empty string, every 600 seconds. A name the dashboard does not
  declare yet is added as a read-only text parameter; one it declares gets the
  `pull` block and `readonly: true`.
- **Remove pull** drops the `pull` block and leaves the parameter.
- **Close** keeps the edits and **Save** persists them with the dashboard, as
  for SQL edits; a broken declaration is refused with the reason. Only a saved
  script runs on the schedule, from the next tick.
- Focus in the script holds the human edit lock, like focus in the SQL.

**Run now** posts `{script, env}` to a new `POST /api/pulls/run`, which
answers `{ok: true, value}` or `{ok: false, message}`. It shares the worker
pool with scheduled pulls, so at most two scripts run at once.

### What a script can call

- `await query(connection, sql, database=None)` returns the rows as lists. It
  runs one statement through the driver's read-only `run_sql`, at most 1,000
  rows, on the saved connection of that name. A locked connection is refused
  (`connection "warehouse" is locked`): a pull has no tab to unlock it from.
- `await fetch(url, params=None, headers=None)` sends a GET with `httpx` and
  returns the parsed body when it is JSON, else its text. The URL's host must
  be listed in the `PULL_FETCH_HOSTS` environment variable (comma-separated
  host names); unset, every `fetch` is refused. Redirects are not followed,
  the body is capped at 1 MB and the request at 10 s.

Both are plain coroutines in a new `backend/queryview/pulls.py`; the script
never holds a connection config or an HTTP client.

### The value

`pull()` must return a string that passes the checks of the PUT route: at most
`MAX_TEXT_PARAM` characters and `sendable`. Those checks move into one helper
both use. A good value goes to `workspaces.store_value`; the PUT route keeps
working, and the last writer wins.

### Errors

A pull that raises, times out, returns something else or is in conflict stores
nothing. Its message, one line, is kept in memory beside the declaration and
returned with the resolved parameter as `pull_error`; the dashboard shows it
under the read-only box. The next good pull clears it.

### Dependency

`pydantic-monty==1.7.0`, pinned exactly: its docs describe the repository, not
the release (`super()`, generators and `io` are documented but absent in
1.7.0). It has wheels for Linux, macOS and Windows and needs Python 3.11, as
QueryView does.

### Docs

- `user_guide/dashboard.md`: "Pulling a workspace value", after "Pushing a
  workspace value": the declaration, the two functions, the error line; and
  the pull editor in "The SQL panel".
- `designs/pulls.md` (new, joins `CONTRIBUTING.md`): scheduler, sandbox,
  conflict rule, and why Monty.
- `architecture/api.md`: `pull_error` on a resolved parameter, and
  `POST /api/pulls/run`.
- `user_guide/docker.md`: `PULL_FETCH_HOSTS` and `PULL_ENV_VARS`.
- `user_guide/viewer_server.md`: one line, pulls do not run there.

### Tests

- **Acceptance** (`e2e/dashboard.spec.ts`): a dashboard with a pull shows the
  pulled value in its read-only box; a failing script shows its error line;
  a pull added with **New pull...**, tried with **Run now** and saved shows
  its value on reopening.
- **Integration** (`backend/queryview/test_pulls.py`, naming `designs/pulls`
  IDs): a changed script runs on the next tick; a conflict runs nothing; the
  server's files, sockets and subprocesses are out of reach; a variable
  both lists name is read; one `env` leaves out, or names without
  `PULL_ENV_VARS` allowing it, is not, by `os.getenv`, `os.environ`
  and `/proc/self/environ`; an
  endless loop and a memory bomb stop at the limit; `fetch` refuses an
  unlisted host and a redirect; `query` refuses a locked connection and a
  write; a non-string or oversized return stores nothing.
- **Unit** (`test_validation.py`, `test_dashboard_params.py`): the `pull`
  block's shape rules, `env` among them.

## Calls made while writing this up

- **The editor lives in the Edit queries popup**, not on a page of its own:
  it reuses the popup's textarea, sizes, edit lock and Save.
- **Run now stores nothing**, like the popup's Execute before a Save: a script
  being written must not overwrite a value dashboards are reading.
- **Inline script, not a file.** Asked for "files we edit and commit like
  dashboard details"; the `params` in `meta.yaml` are exactly that, with no
  new entity. Approach 2 remains open if a real `.py` file matters.
- **A conflict runs nothing** rather than picking a winner: running the wrong
  script is worse than keeping the last value.
- **No off switch.** A pull's SQL reach is what a federated dashboard already
  has, and `fetch` is off until the operator lists hosts.
- **Environment variables pass through two lists:** the operator's
  `PULL_ENV_VARS` and the pull's own `env`. `fetch` takes `headers` so a
  passed token is usable.
- **Status in memory, not in the database:** a restart re-pulls everything
  anyway.

## Left to the builder

- A session-less lookup of a saved connection in `connect.py`
  (`connection_target` needs a session id).
- Whether the scheduler reads `dashboards.params` directly or through the
  dashboards store.
- Whether to turn on Monty's type checking on save, so an unsupported API is
  reported before the first pull.
- Where the `PULL_FETCH_HOSTS` list is parsed and how a host with a port
  matches.
