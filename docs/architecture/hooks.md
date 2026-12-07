# Hooks

How QueryView runs a hook's script. A hook is `async def hook() -> str`; each
run feeds the script followed by `await hook()` to a sandbox and takes the
return value. The code is `backend/queryview/hook_run.py`.

## The schedule

<!-- req: schedule -->
One task, started in the app's `lifespan`, wakes every 5 seconds. Each tick it
reads the saved hooks of every workspace and runs those that are due. Nothing
hooks into save, sync or delete: the next tick sees the change.

- A hook is due when it has never run in this process, when it was saved since
  its last run, or when `every` seconds have passed.
- Due hooks run one after another, so a hook never overlaps itself.
- A good run stores its value as the workspace parameter of the hook's name. A
  failed run stores nothing, keeps the last value and records its one-line
  error until the next good run. One hook's failure, whatever it is, does not
  stop the others or the loop.
- What ran last, when, and how it ended is kept in memory, and dropped for a
  hook that is deleted or renamed. A restart runs everything once.

**Why in memory:** a restart runs every hook again anyway, so a stored status
would only repeat what the next tick says.

## The sandbox

<!-- req: sandbox-walls -->
The script runs in a Monty worker process of its own, started for the run and
ended with it. Monty is a Python interpreter with no I/O of its own: the
script can read no file of the server, open no socket and start no process,
and `socket`, `subprocess` and `ctypes` do not exist. The run is given no
mount and no inputs, and its only `os` handler is its environment (below), so
`open` finds no file. It reaches the outside only through the host functions
the server passes in. `print` output is dropped.

<!-- req: limits -->
| Limit | Value | Enforced by |
|---|---|---|
| Script CPU time | 10 s | Monty `max_feed_duration_secs` |
| Memory | 64 MB | Monty `max_memory` |
| Host calls | 100 | Monty `max_suspensions` |
| Whole run, waits included | 60 s | `asyncio.wait_for` around the run |

A run that hits a limit fails with Monty's error, one line.

## What a script can call

Both are plain coroutines in `hook_run.py`; the script never holds a
connection config or an HTTP client. A refusal raises in the script, which
fails the run unless the script catches it.

<!-- req: host-query -->
`await query(connection, sql, database=None)` returns the rows as lists. It
runs one statement through the driver's read-only `run_sql`, at most 1,000
rows, on the saved connection of that name. A locked connection is refused
(`connection "warehouse" is locked`): a scheduled run has no tab to unlock it
from, and **Run now** follows the same rule so that it predicts the schedule.

<!-- req: host-fetch -->
`await fetch(url, params=None, headers=None)` sends a GET and returns the
parsed body when it is JSON, else its text. The URL's host must be listed in
`HOOK_FETCH_HOSTS` (comma-separated host names); unset, every `fetch` is
refused. Redirects are not followed, the body is capped at 1 MB and the
request at 10 s.

## Environment variables

<!-- req: env-lists -->
A script reads a variable of the server only when two lists both name it:
`HOOK_ENV_VARS`, set by the operator (comma-separated names), and the hook's
`env`. Each run gets an environment of its own holding the variables its
`env` names, read when the run starts.

- Without `env` the environment is empty: `os.getenv` returns `None` and
  `os.environ` is `{}`.
- A name in `env` that `HOOK_ENV_VARS` lacks fails the run before the script
  starts: `<NAME> is not in HOOK_ENV_VARS`. The check runs at each run, not on
  save: the setting differs per server.
- A name both lists hold but the server does not set reads as unset.

**Why two lists:** only the operator knows what the server's environment
holds, so the operator sets the ceiling; `env` keeps each script to the
variables it needs.

## The value

<!-- req: value -->
`hook()` must return a string that the workspace value route would take: at
most `MAX_TEXT_PARAM` characters and sendable. A run that returns anything
else, raises, or has no `async def hook()` fails with one line for the user.

## Why Monty

Monty (`pydantic-monty`, pinned exactly) has no I/O of its own, runs in its
own worker processes and adds no dependency. CPython on WebAssembly
(`pysandbox-wasi`) gives full Python but is a beta of 63 MB and seven
dependencies, at 62 ms a run against Monty's 1 ms; it is the fallback if
Monty's Python subset proves too small. A container per run needs a second
runtime and the Docker socket.

## Related docs

- [dashboard.md](../user_guide/dashboard.md#workspace-parameters) — the workspace parameters a hook sets.
