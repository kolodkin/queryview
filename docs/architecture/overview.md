# Architecture overview

The components of QueryView and the contracts between them: [api.md](./api.md)
(endpoints), [mcp.md](./mcp.md) (agent tools),
[storage.md](./storage.md) (the data directory) and
[viewer_server_api.md](./viewer_server_api.md) (the viewer server). How
components work together: [sessions.md](./sessions.md) (session rows and
claims), [dashboards.md](./dashboards.md) (dashboard query runs) and
[scripts.md](./scripts.md) (splitting a script).

## Components

```
+-----+  /api  +-------------+------>+---------------+
| SPA |------->| FastAPI app |       | session store |
+-----+        +-------------+       +---------------+
   ^            |      |   |
   |            |      |   +-------->+---------+
   |            |      |             | drivers |
   |            |      v             +---------+
   |            |   +------------+
   |            |   | MCP server |  /mcp/
   |            |   +------------+
   |            |      |
+---------+     |      |
| remote  |<----+------+
| channel |
+---------+
FastAPI app --> git sync;  viewer server runs as its own process
```

## Contracts

Stated on the page that owns them:

- Where all state lives: [storage.md](./storage.md#storage--migrations).
- Which session a request acts on: [api.md](./api.md).
- Arming as the gate to the agent channel: [mcp.md](./mcp.md#security).
- What a locked connection refuses: [mcp.md](./mcp.md#security).
- How a dashboard's HTML is isolated: [below](#isolation--security).
- The redirect onto the MCP mount: [api.md](./api.md).

<!-- req: driver-contract -->
Every registered driver answers the shared operations (parse, config round trip, tables, fields, rows, text, databases) with the same typed results or an error.

<!-- req: static-spa -->
The backend serves the built SPA's files, falls back to `index.html` for client-side routes, and answers `404` for a missing file.

## Isolation & security

The HTML renders in
`<iframe sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox" srcdoc=…>`
**without** `allow-same-origin`, giving it an opaque origin: it can run JS and load CDN
assets but cannot read the app's storage or call `/api/*` as the session (it
has neither the session id nor any credential). A link the page opens with
`target="_blank"` lands in a normal tab. The page cannot print or download;
[Snapshot](../user_guide/dashboard.md#snapshot) is the way out; its file runs no script because the
host puts a script-blocking policy ahead of the frame's text. Data reaches the page only through the
injected `window.queries` and the [widget](../user_guide/dashboard.md#widgets) replies; the
`window.queries` JSON has `<` escaped so result data containing `</script>` can't break out
of the prologue.

Persisted dashboards are shared via SQLite and keyed by name within their
[workspace](../user_guide/workspace.md). The agent HTML
is untrusted and confined to the sandbox; it never sees connection secrets or
the session id.

## Read-only connections

<!-- req: read-only-connection -->
Every driver config carries `read_only`, off unless the body sends JSON
`true`; a value that is no boolean is refused. With it on, the driver's
script run hands each statement to its own `run_sql`
([mcp.md](./mcp.md)); every other driver method is read-only already. A
re-save drops the cached state of every session on the connection, so each
rebuilds from the saved row.

What a user sees of it is in
[connect.md](../user_guide/connect.md#read-only-connections). What `run_sql`
refuses, a read-only script statement is refused too:

- Postgres: `COPY` and `DO`.
- MySQL: `INTO OUTFILE` and `INTO DUMPFILE`.
- Neo4j: `TERMINATE TRANSACTIONS`.
- DuckDB: anything but one query-shaped statement.
- ClickHouse: a `SET`, a statement naming its own `FORMAT`, and one longer
  than the server's URI limit, since it travels in the URL.

The split, the row cap and the stop at the first failure stay the script
run's.

## Related docs

- [api.md](./api.md) — the HTTP endpoint reference.
- [sessions.md](./sessions.md) — how a session is stored.
- [dashboards.md](./dashboards.md) — how a dashboard's queries run.
- [mcp.md](./mcp.md) — MCP tools and the channel behind arming.
- [storage.md](./storage.md) — the data directory and migrations.
- [viewer_server_api.md](./viewer_server_api.md) — the viewer server's endpoints.
