# Held connections: the holder

How a session's connections are kept open between its calls. What is held,
and when it closes, is in
[connections.md](../architecture/connections.md#held-connections).

## Two parts

In `backend/queryview/drivers/held.py`:

<!-- req: description -->
- **A description**, written by each driver that holds something (Postgres,
  MySQL, Neo4j): how to open a connection, close it, reset it and tell that
  the server closed it, and which database an idle one keeps from being
  dropped. Its fields are what a connection is held per, after the session:
  two calls with equal descriptions share a connection.
- **The holder**, one for the process: it keeps each session's idle
  connections by description. A call takes one out, or opens one, and the
  holder resets it and puts it back after; the idle time, the cap and every
  close are its.

The session layer tells the holder which session a call runs for, and when
one goes; it knows no driver. ClickHouse and GraphQL are outside it: their
shared HTTP client holds nothing of a session.

**Why a description, not a pool per driver:** the rules on when a connection
may be reused are the same for every driver and easy to get wrong, so they
are written once; a driver adds only what differs, its reset.
