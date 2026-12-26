# Architecture overview

The components of QueryView and the contracts between them: [api.md](./api.md)
(endpoints), [mcp.md](./mcp.md) (agent tools),
[storage.md](./storage.md) (the data directory) and
[viewer_server.md](./viewer_server.md) (the viewer server). How
components work together: [session.md](./session.md) (session rows and
claims), [dashboard.md](./dashboard.md) (dashboard query runs) and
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
- How a dashboard's HTML is isolated: [dashboard.md](./dashboard.md#isolation--security).
- The redirect onto the MCP mount: [mcp.md](./mcp.md#the-mount).

- Every driver answers each call (parse, config round trip, tables, fields, rows, text,
  databases, script) with the same typed result, or a typed error.
  <!-- req: query, drivers, contract -->

- The backend serves the built SPA's files, answers client-side routes with
  `index.html`, and a missing file with a `404`. <!-- req: app, serving, files -->
- Only a file whose URL carries its content hash is cached for good; `index.html` never
  is. <!-- req: app, serving, cached -->
- Without a build on disk every page is a `404`. <!-- req: app, serving, no build -->
- The viewer server's page has no client-side routes, so any other path is a `404`.
  <!-- req: app, serving, viewer page -->
- The API-only app has the same routes without the frontend, and importing the module
  builds neither. <!-- req: app, serving, api only -->
