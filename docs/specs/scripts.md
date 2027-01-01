# Script splitting

How the Scripts page and the server agree on a script's statements. What a
user sees of the split is in [scripts.md](../user_guide/scripts.md#statements).

## One split, twice

The server splits a script to run each statement; the page splits it to find the
statement under the cursor (**▶ Run**) and to mark the k-th statement when the
k-th result failed.

- The server and the page split a script into the same statements, on every dialect.
  <!-- req: scripts, statements, same split -->
- The split skips `'…'` (a backslash escapes the next character, as in ClickHouse and
  Postgres `E''` strings), `"…"`, `` `…` ``, `$$…$$` and `$tag$…$tag$` bodies, `-- …`
  and `/* … */`. <!-- req: scripts, statements, quoted, sql -->
- On MySQL `"…"` takes backslash escapes.
  <!-- req: scripts, statements, quoted, mysql -->
- On Neo4j `"…"` takes backslash escapes.
  <!-- req: scripts, statements, quoted, cypher -->
- On GraphQL the split skips strings, `"""` block strings and `#` comments.
  <!-- req: scripts, statements, quoted, graphql -->
- A cursor just past a `;` on the same line is on the statement it ends.
  <!-- req: scripts, run, current, after semicolon -->
- A cursor on a blank line is on the statement below, or on the last one after the
  script's end. <!-- req: scripts, run, current, blank line -->

Both first blank every quote and comment to spaces, keeping the text's length,
then cut at each `;` left. The backend's version is `mask_sql` in the
`queryview/drivers/` package, the page's is in `frontend/src/app/scriptRun.ts`;
one list of scripts and their statements, `split_cases.json` in the drivers
package, is checked against both.

## Why

The page splits for itself because **▶ Run** must know the statement before
anything is sent, without a round trip. The server splits again rather than
trust the page's, because an agent's `run_script` has no page.

## Running a statement

- A driver opens one connection for a script and closes it after.
  <!-- req: scripts, run, one connection, drivers -->
- ClickHouse gives a script's requests one `session_id`.
  <!-- req: scripts, run, one connection, clickhouse -->
- A statement gets the script timeout of 10 minutes, not the session's query timeout.
  <!-- req: scripts, run, time limit, drivers -->
- A script's result ends with its first failed statement.
  <!-- req: scripts, errors, stop, drivers -->
- A failed connect is reported against the whole script.
  <!-- req: scripts, errors, connect -->
- A DuckDB statement that fails only when its rows are read is a failed statement.
  <!-- req: scripts, errors, stop, lazy -->
- A driver reads one row past the cap to set `truncated`.
  <!-- req: scripts, rows, cap, drivers -->
- Postgres reads a script's rows through a cursor, so a big `SELECT` never lands whole
  in the backend. <!-- req: scripts, rows, cap, postgres -->
- On DuckDB a write reports `OK`, and one with `RETURNING` its rows.
  <!-- req: scripts, rows, status, duckdb -->
- Each ClickHouse statement is an HTTP `POST`, since a `GET` is read-only there, with
  `default_format=JSONCompact`. <!-- req: scripts, clickhouse, post -->

- DuckDB refuses one file opened in two modes by one process, so a script waits until
  the file's queries close, and a query until the script does.
  <!-- req: scripts, files, duckdb, wait -->
- A script or a query that has waited 30 seconds for the file fails with `database file
  busy`. <!-- req: scripts, files, duckdb, busy -->

## The cap on MySQL

- A read (`SELECT`, `SHOW`, …) past the cap is ended with `KILL QUERY` from a second
  connection, and that is not an error. <!-- req: scripts, mysql, cap, killed -->
- A `SELECT` inside a transaction is read to its end, since a `FOR UPDATE` locks only
  the rows it reaches. <!-- req: scripts, mysql, cap, transaction -->
- A `CALL` is read to its end, since a procedure may still write after its first result.
  <!-- req: scripts, mysql, cap, call -->
- When the kill is refused, the rest is read to its end.
  <!-- req: scripts, mysql, cap, no kill -->

## A result as a graph

What is drawn is in [scripts.md](../user_guide/scripts.md#rows-as-a-graph).

- A run sends no query for the graph: `/api/db/execute` only says, in `row_graph`,
  whether the connection can be asked for one. <!-- req: scripts, sql graph, asked, run -->
- `/api/db/script-graph` takes the script that ran and its last result's columns, and
  answers with the `graph` or the reason there is none.
  <!-- req: scripts, sql graph, asked, route -->

```json
{"nodes": [{"table": "books", "key": [0], "columns": [["id", 0], ["author_id", 1]]},
           {"table": "authors", "key": [2], "columns": [["id", 2]]}],
 "links": [{"type": "books_author_fkey", "start": 0, "end": 1, "on": [[1, 2]]}]}
```

- Numbers are column positions; a link's `start` and `end` are positions in `nodes`, and
  `on` pairs the foreign key's columns with the referenced ones.
  <!-- req: scripts, sql graph, plan -->
- The two sides of a self-join are two nodes of the plan.
  <!-- req: scripts, sql graph, plan, self join -->
- The page draws a node only for a key without nulls, and a link only where the values of
  `on` match. <!-- req: scripts, sql graph, plan, applied -->
- A node or relationship has the id the Explorer gives it.
  <!-- req: scripts, sql graph, plan, ids -->

On Postgres, where the driver does not say which table a column came from:

- The last statement alone is made a temporary view, without running it again, in a
  transaction that is rolled back. <!-- req: scripts, sql graph, postgres, view -->
- A statement of the lookup stops after 2 seconds, so another session's lock on a table
  does not hold it. <!-- req: scripts, sql graph, postgres, bounded -->
- When the view cannot be made or read, the reason is the database's error.
  <!-- req: scripts, sql graph, postgres, failed -->
- A connection marked **Read-only** draws its results too.
  <!-- req: scripts, sql graph, postgres, read only -->
- The keys are read again for each lookup, not taken from the Explorer's
  [cache](./explorer.md#rows-as-a-graph). <!-- req: scripts, sql graph, postgres, catalog -->

So a standby server, or a user without the `TEMPORARY` right, gets no graph.

The script's connection is given up when the run ends, so the lookup runs on another one,
where a name can mean another table. It draws nothing when:

- the statement's column names and types are not the result's: the tables changed since
  the run; <!-- req: scripts, sql graph, unsure, changed -->
- other statements ran first, and a table or view the last one reads has a namesake in
  another schema: one of them may have changed the `search_path`, even inside a function;
  <!-- req: scripts, sql graph, unsure, namesake -->
- an earlier statement mentions temporary tables, which are gone;
  <!-- req: scripts, sql graph, unsure, temporary -->
- an earlier statement opened a transaction that none ended, so its changes are undone.
  <!-- req: scripts, sql graph, unsure, open transaction -->

**Why not ask during the run:** that costs every run a round trip, an agent's included.
Two cases are left: a stored function that makes a temporary table named like a real one
with the same columns, and a namesake with the same columns that takes the name over
between the run and the lookup.

**Why a view:** Postgres sends each column's table with a result, but asyncpg drops it.
The view's stored query tree holds the same. `EXPLAIN` names a column only by alias, and
not in every plan; a second driver or a SQL parser would be a new dependency.

## Running a script over HTTP

- `/api/db/execute` answers one entry per statement run, with its text, status or rows,
  and time. <!-- req: scripts, run, all, route -->
- A blank script is a `400`; no session or no selected database is a `409`.
  <!-- req: scripts, run, all, refused -->

## DuckDB logging

- DuckDB's logging is off until a script turns it on.
  <!-- req: scripts, files, no reach, logging, off -->
- With external file access off, a script logs in memory only: `SET enable_logging = true`,
  then read `duckdb_logs`. Any other destination, and `CALL enable_logging()`, which always
  sets one, is refused; other options stay settable.
  <!-- req: scripts, files, no reach, logging -->

**Why:** DuckDB 2.0.1 accepts a log file it may not open, then aborts the whole
server when the connection closes.

The log is gone when the script ends. It shows a `SELECT` inside the wrapper that
caps its rows.

## Saved scripts

A [saved script](../user_guide/scripts.md#save-a-script) is scoped like a
hook, and [kept in git](../user_guide/gitsync.md#repository-layout) like one.

- `/api/scripts` saves, lists, renames and deletes a workspace's scripts by name.
  <!-- req: scripts, save, api -->
- A script breaking its limits is refused with the reason, `400`.
  <!-- req: scripts, save, limits, api -->
- A script name breaking its rule is refused with the reason, `400`.
  <!-- req: scripts, save, name rule, api -->
- Renaming to a taken name is a `409`, an unknown script a `404`.
  <!-- req: scripts, save, rename, refused -->

| Method | Path                          | Body / params                 | Description |
| ------ | ----------------------------- | ----------------------------- | ----------- |
| GET    | `/api/scripts`                | `?workspace=`                 | `{scripts:[{name, updated_at, error}]}`, ordered by name. |
| GET    | `/api/scripts/{name}`         | `?workspace=`                 | `{name, script, updated_at, rev}`, `404 {error:"not found"}`, or `422` for a broken one. |
| POST   | `/api/scripts`                | `{name, script, rev?, workspace?}` | Save a script. `{ok, committed, sha, rev}`; a stale `rev` → `409`; a field breaking its [rule](../user_guide/scripts.md#save-a-script) → `400` with the reason. |
| POST   | `/api/scripts/{name}/rename`  | `{new_name, workspace?}`      | `{ok, committed, …}`; a bad `new_name` → `400`, unknown → `404`, taken → `409`. |
| DELETE | `/api/scripts/{name}`         | `?workspace=`                 | `{ok, committed, …}`; unknown → `404`. |
