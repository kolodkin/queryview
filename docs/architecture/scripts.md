# Script splitting

How the Scripts page and the server agree on a script's statements. What a
user sees of the split is in [scripts.md](../user_guide/scripts.md#statements).

## One split, twice

The server splits a script to run each statement; the page splits it to find the
statement under the cursor (**▶ Run**) and to mark the k-th statement when the
k-th result failed.

- **scripts, statements, same split:** the server and the page split a script into
  the same statements, on every dialect.
- **scripts, statements, quoted, sql:** the split skips `'…'` (a backslash escapes
  the next character, as in ClickHouse and Postgres `E''` strings), `"…"`,
  `` `…` ``, `$$…$$` and `$tag$…$tag$` bodies, `-- …` and `/* … */`.
- **scripts, statements, quoted, mysql:** on MySQL `"…"` takes backslash escapes.
- **scripts, statements, quoted, cypher:** on Neo4j `"…"` takes backslash escapes.
- **scripts, statements, quoted, graphql:** on GraphQL the split skips strings,
  `"""` block strings and `#` comments.
- **scripts, run, current, after semicolon:** a cursor just past a `;` on the same
  line is on the statement it ends.
- **scripts, run, current, blank line:** a cursor on a blank line is on the
  statement below, or on the last one after the script's end.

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

- **scripts, run, one connection, drivers:** a driver opens one connection for a
  script and closes it after; ClickHouse gives its requests one `session_id`.
- **scripts, run, time limit, drivers:** a statement gets the script timeout of 10
  minutes, not the session's query timeout.
- **scripts, errors, stop, drivers:** a script's result ends with its first failed
  statement; a failed connect is reported against the whole script.
- **scripts, errors, stop, lazy:** a DuckDB statement that fails only when its rows
  are read is a failed statement.
- **scripts, rows, cap, drivers:** a driver reads one row past the cap to set
  `truncated`; Postgres reads through a cursor, so a big `SELECT` never lands
  whole in the backend.
- **scripts, rows, status, duckdb:** on DuckDB a write reports `OK`, and one with
  `RETURNING` its rows.
- **scripts, clickhouse, post:** each ClickHouse statement is an HTTP `POST`, since
  a `GET` is read-only there, with `default_format=JSONCompact`.

- **scripts, files, duckdb, busy:** DuckDB refuses one file opened in two modes by
  one process, so a script waits until the file's queries close, and a query
  until the script does; after 30 seconds either fails with `database file busy`.

## The cap on MySQL

- **scripts, mysql, cap, killed:** a read (`SELECT`, `SHOW`, …) past the cap is
  ended with `KILL QUERY` from a second connection, and that is not an error.
- **scripts, mysql, cap, transaction:** a `SELECT` inside a transaction is read to
  its end, since a `FOR UPDATE` locks only the rows it reaches.
- **scripts, mysql, cap, call:** a `CALL` is read to its end, since a procedure may
  still write after its first result.
- **scripts, mysql, cap, no kill:** when the kill is refused, the rest is read to
  its end.
