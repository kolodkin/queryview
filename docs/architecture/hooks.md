# Hooks

How QueryView runs a hook's script. A hook is `async def hook() -> str`; each
run feeds the script followed by `await hook()` to a sandbox and takes the
return value. The code is `backend/queryview/hook_run.py`.

## The schedule

One task, started in the app's `lifespan`, drives the schedule. Nothing hooks
into save, sync or delete: the next tick sees the change.

- The task wakes every 5 seconds, reads the saved hooks of every workspace and runs
  those that are due. <!-- req: hooks, schedule, tick -->
- A hook is due when it has never run in this process, so a restart runs everything
  once. <!-- req: hooks, schedule, due, first -->
- A hook is due when it was saved since its last run.
  <!-- req: hooks, schedule, due, saved -->
- A hook is due when `every` seconds have passed since its last run.
  <!-- req: hooks, schedule, due, interval -->
- Due hooks run one after another, so a hook never overlaps itself.
  <!-- req: hooks, schedule, order -->
- What ran last, when, and how it ended is kept in memory, and dropped for a hook that
  is deleted or renamed. <!-- req: hooks, schedule, status -->
- A hook whose workspace is deleted during the tick stores nothing.
  <!-- req: hooks, schedule, workspace deleted -->
- A good run stores its value as the workspace parameter of the hook's name.
  <!-- req: hooks, value, store -->
- A failed run stores nothing, keeps the last value and records its one-line error.
  <!-- req: hooks, failure, record -->
- The next good run clears the error. <!-- req: hooks, failure, clear -->
- One hook's failure, whatever it is, does not stop the others or the loop.
  <!-- req: hooks, failure, isolation -->

**Why in memory:** a restart runs every hook again anyway, so a stored status
would only repeat what the next tick says.

## The sandbox

Monty is a Python interpreter with no I/O of its own. The run is given no mount
and no inputs, and its only `os` handler is its environment (below). It reaches
the outside only through the host functions the server passes in.

- The script runs in a worker process of its own, started for the run and ended with it.
  <!-- req: hooks, sandbox, process -->
- The script can read no file of the server, open no socket and start no process.
  <!-- req: hooks, sandbox, no io -->
- The modules `socket`, `subprocess` and `ctypes` do not exist in a script.
  <!-- req: hooks, sandbox, modules -->
- A script's `print` output is dropped. <!-- req: hooks, sandbox, print -->

A run that hits a limit fails with Monty's error, one line.

- A script gets 10 s of CPU time (Monty `max_feed_duration_secs`).
  <!-- req: hooks, limits, cpu -->
- A script gets 64 MB of memory (Monty `max_memory`).
  <!-- req: hooks, limits, memory -->
- A script gets 100 host calls (Monty `max_suspensions`).
  <!-- req: hooks, limits, calls -->
- A script gets 60 s for the whole run, waits included (`asyncio.wait_for` around the
  run). <!-- req: hooks, limits, time -->

## What a script can call

Both are plain coroutines in `hook_run.py`; the script never holds a
connection config or an HTTP client.

- A refused call raises in the script, which fails the run unless the script catches it.
  <!-- req: hooks, host calls, refusal -->

`await query(connection, query, database=None)` goes through the driver's
`run_query`:

- `query` returns the rows as lists. <!-- req: hooks, query, rows -->
- `query` returns at most 1,000 rows. <!-- req: hooks, query, cap -->
- `query` runs one read-only statement. <!-- req: hooks, query, read only -->
- `query` refuses a locked connection (`connection "warehouse" is locked`).
  <!-- req: hooks, query, locked -->
- `query` refuses a name that is no saved connection (`unknown connection "nowhere"`).
  <!-- req: hooks, query, unknown connection -->
- **Run now** and the schedule read any saved DuckDB or SQLite file; only the agent's
  `run_hook` is held to the [agent file paths](./mcp.md#agent-file-paths).
  <!-- req: hooks, query, any file -->

**Why refuse a locked connection:** a scheduled run has no tab to unlock it
from, and **Run now** follows the same rule so that it predicts the schedule.

`await fetch(url, params=None, headers=None)` sends a GET:

- `fetch` returns the parsed body when it is JSON, else its text.
  <!-- req: hooks, fetch, body -->
- The host of a `fetch` URL must be listed in `HOOK_FETCH_HOSTS` (comma-separated host
  names); unset, every `fetch` is refused. <!-- req: hooks, fetch, hosts -->
- `fetch` does not follow a redirect. <!-- req: hooks, fetch, redirect -->
- `fetch` refuses a status other than 2xx (`HTTP 404`).
  <!-- req: hooks, fetch, error status -->
- The body of a `fetch` is capped at 1 MB. <!-- req: hooks, fetch, size -->
- A `fetch` request is capped at 10 s. <!-- req: hooks, fetch, time -->

## Environment variables

`HOOK_ENV_VARS` is set by the operator (comma-separated names); `env` belongs to
the hook. Each run gets an environment of its own, read when the run starts.

- A script reads a variable of the server only when `HOOK_ENV_VARS` and the hook's `env`
  both name it. <!-- req: hooks, environment, both lists -->
- Without `env`, a script's environment is empty: `os.getenv` returns `None` and
  `os.environ` is `{}`. <!-- req: hooks, environment, empty -->
- A name in `env` that `HOOK_ENV_VARS` lacks fails the run before the script starts:
  `<NAME> is not in HOOK_ENV_VARS`. <!-- req: hooks, environment, not listed -->
- A name both lists hold but the server does not set reads as unset.
  <!-- req: hooks, environment, unset -->

The lists are checked at each run, not on save: the setting differs per server.

**Why two lists:** only the operator knows what the server's environment
holds, so the operator sets the ceiling; `env` keeps each script to the
variables it needs.

## The value

- `hook()` must return a string that the workspace value route would take: at most
  `MAX_TEXT_PARAM` characters and sendable. <!-- req: hooks, value, text -->
- A run that returns anything else, raises, or has no `async def hook()` fails with one
  line for the user. <!-- req: hooks, value, invalid -->

## Agent tools

An agent drafts a hook over MCP ([mcp.md](./mcp.md)):

- `run_hook` runs the draft once and returns its value or its one-line error; nothing is
  stored. <!-- req: hooks, agent, run, tool -->
- `push_hook` is refused while the browser holds the session's edit lock.
  <!-- req: hooks, agent, blocked, lock -->

## Why Monty

Monty (`pydantic-monty`, pinned exactly) has no I/O of its own, runs in its
own worker processes and adds no dependency. CPython on WebAssembly
(`pysandbox-wasi`) gives full Python but is a beta of 63 MB and seven
dependencies, at 62 ms a run against Monty's 1 ms; it is the fallback if
Monty's Python subset proves too small. A container per run needs a second
runtime and the Docker socket.
