# Neo4j: reuse the driver across requests

## Why

`drivers/neo4j.py` builds a new `AsyncGraphDatabase.driver` for every request
and closes it after, so each query pays a fresh TCP + TLS + Bolt handshake and
login: about 1.7 s on a remote server. A federated dashboard with one Neo4j
query per tenant, or the Explorer listing labels, pays it on every call.

## Approaches

1. **Keep one driver per connection config (chosen).** The neo4j driver is
   built to be long-lived: it holds its own connection pool, and a session
   borrows a pooled connection. Cache the driver; keep opening a session per
   request. Same shape as ClickHouse's shared `httpx.AsyncClient`
   (`close_client` on shutdown).
2. **Keep a session open per connection.** Sessions are not safe to share
   between concurrent requests (a dashboard runs 5 at once); rejected.
3. **Cache with a TTL / LRU.** More code for a handful of connections per
   server; rejected until the count grows.

## Design

- Cache key: `(event loop, host, port, username, password)`. The loop is in
  the key because a driver is bound to the loop that made it (tests and the
  MCP thread run their own).
- `connection_timeout` stays as today, taken from the request that creates
  the driver; per-query timeouts are unchanged (`_query`).
- A session per request, read or write access as today.
- `close_drivers()` closes every cached driver; the app and the viewer server
  call it on shutdown beside `close_client()`.
- An edited connection (new password, host) gets a new key, so a new driver;
  the old one stays idle until shutdown. `shortcut:` comment names this.
- A dropped server connection: the driver's pool detects dead connections
  and reconnects on the next session, so no extra handling.

## Docs and tests

- `docs/architecture/neo4j.md` "Connection": one driver per connection,
  reused, its pool's connections shared by requests; closed on shutdown. New
  req id.
- Test (beside the driver): two requests on one config build one driver; a
  different password builds a second; `close_drivers` empties the cache.
  Neo4j e2e in CI covers the real server.
- CHANGELOG **Changed**: Neo4j requests reuse one connection pool per
  connection instead of connecting each time.
