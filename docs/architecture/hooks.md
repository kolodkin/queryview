# Hooks

How QueryView runs a hook's script. A hook is `async def hook() -> str`; each
run feeds the script followed by `await hook()` to a sandbox and takes the
return value. The code is `backend/queryview/hook_run.py`.

## The schedule

One task, started in the app's `lifespan`, drives the schedule. Nothing hooks
into save, sync or delete: the next tick sees the change.

- **hooks, schedule, tick:** the task wakes every 5 seconds, reads the saved
  hooks of every workspace and runs those that are due.
- **hooks, schedule, due, first:** a hook is due when it has never run in this
  process, so a restart runs everything once.
- **hooks, schedule, due, saved:** a hook is due when it was saved since its
  last run.
- **hooks, schedule, due, interval:** a hook is due when `every` seconds have
  passed since its last run.
- **hooks, schedule, order:** due hooks run one after another, so a hook never
  overlaps itself.
- **hooks, schedule, status:** what ran last, when, and how it ended is kept in
  memory, and dropped for a hook that is deleted or renamed.
- **hooks, schedule, workspace deleted:** a hook whose workspace is deleted
  during the tick stores nothing.
- **hooks, value, store:** a good run stores its value as the workspace
  parameter of the hook's name.
- **hooks, failure, record:** a failed run stores nothing, keeps the last value
  and records its one-line error.
- **hooks, failure, clear:** the next good run clears the error.
- **hooks, failure, isolation:** one hook's failure, whatever it is, does not
  stop the others or the loop.

**Why in memory:** a restart runs every hook again anyway, so a stored status
would only repeat what the next tick says.

## The sandbox

Monty is a Python interpreter with no I/O of its own. The run is given no mount
and no inputs, and its only `os` handler is its environment (below). It reaches
the outside only through the host functions the server passes in.

- **hooks, sandbox, process:** the script runs in a worker process of its own,
  started for the run and ended with it.
- **hooks, sandbox, no io:** the script can read no file of the server, open no
  socket and start no process.
- **hooks, sandbox, modules:** `socket`, `subprocess` and `ctypes` do not exist.
- **hooks, sandbox, print:** `print` output is dropped.

A run that hits a limit fails with Monty's error, one line.

- **hooks, limits, cpu:** 10 s of script CPU time (Monty
  `max_feed_duration_secs`).
- **hooks, limits, memory:** 64 MB of memory (Monty `max_memory`).
- **hooks, limits, calls:** 100 host calls (Monty `max_suspensions`).
- **hooks, limits, time:** 60 s for the whole run, waits included
  (`asyncio.wait_for` around the run).

## What a script can call

Both are plain coroutines in `hook_run.py`; the script never holds a
connection config or an HTTP client.

- **hooks, host calls, refusal:** a refusal raises in the script, which fails
  the run unless the script catches it.

`await query(connection, query, database=None)` goes through the driver's
`run_query`:

- **hooks, query, rows:** it returns the rows as lists.
- **hooks, query, cap:** it returns at most 1,000 rows.
- **hooks, query, read only:** it runs one read-only statement.
- **hooks, query, locked:** a locked connection is refused
  (`connection "warehouse" is locked`).
- **hooks, query, unknown connection:** a name that is no saved connection is
  refused (`unknown connection "nowhere"`).
- **hooks, query, any file:** **Run now** and the schedule read any saved DuckDB or
  SQLite file; only the agent's `run_hook` is held to the
  [agent file paths](./mcp.md#agent-file-paths).

**Why refuse a locked connection:** a scheduled run has no tab to unlock it
from, and **Run now** follows the same rule so that it predicts the schedule.

`await fetch(url, params=None, headers=None)` sends a GET:

- **hooks, fetch, body:** it returns the parsed body when it is JSON, else its
  text.
- **hooks, fetch, hosts:** the URL's host must be listed in `HOOK_FETCH_HOSTS`
  (comma-separated host names); unset, every `fetch` is refused.
- **hooks, fetch, redirect:** a redirect is not followed.
- **hooks, fetch, error status:** a status other than 2xx is refused
  (`HTTP 404`).
- **hooks, fetch, size:** the body is capped at 1 MB.
- **hooks, fetch, time:** the request is capped at 10 s.

## Environment variables

`HOOK_ENV_VARS` is set by the operator (comma-separated names); `env` belongs to
the hook. Each run gets an environment of its own, read when the run starts.

- **hooks, environment, both lists:** a script reads a variable of the server
  only when `HOOK_ENV_VARS` and the hook's `env` both name it.
- **hooks, environment, empty:** without `env` the environment is empty:
  `os.getenv` returns `None` and `os.environ` is `{}`.
- **hooks, environment, not listed:** a name in `env` that `HOOK_ENV_VARS` lacks
  fails the run before the script starts: `<NAME> is not in HOOK_ENV_VARS`.
- **hooks, environment, unset:** a name both lists hold but the server does not
  set reads as unset.

The lists are checked at each run, not on save: the setting differs per server.

**Why two lists:** only the operator knows what the server's environment
holds, so the operator sets the ceiling; `env` keeps each script to the
variables it needs.

## The value

- **hooks, value, text:** `hook()` must return a string that the workspace value
  route would take: at most `MAX_TEXT_PARAM` characters and sendable.
- **hooks, value, invalid:** a run that returns anything else, raises, or has no
  `async def hook()` fails with one line for the user.

## Agent tools

An agent drafts a hook over MCP ([mcp.md](./mcp.md)):

- **hooks, agent, run, tool:** `run_hook` runs the draft once and returns its
  value or its one-line error; nothing is stored.
- **hooks, agent, blocked, lock:** `push_hook` is refused while the browser
  holds the session's edit lock.

## Why Monty

Monty (`pydantic-monty`, pinned exactly) has no I/O of its own, runs in its
own worker processes and adds no dependency. CPython on WebAssembly
(`pysandbox-wasi`) gives full Python but is a beta of 63 MB and seven
dependencies, at 62 ms a run against Monty's 1 ms; it is the fallback if
Monty's Python subset proves too small. A container per run needs a second
runtime and the Docker socket.
