# Scripts — the SQL scratchpad

The **Scripts** page (`/scripts`) is a flat SQL textbox: whatever you type runs
**as written** against the session's selected database — `CREATE`, `INSERT`,
`ALTER`, `DROP` included — with no pagination wrapper and no column pickers.
A dashboard's [**New query**](./dashboard.md#the-page-dashboard) wraps a
single `SELECT` for paging, saving and presentation; the MCP `run_query` tool
stays read-only (see
[Agent pushes](#agent-pushes) for the script tools). Before a
database is selected the page redirects to Connect.

## Run a script

Type a script, then run one statement of it or all of it.

- **scripts, run, as written:** a `;`-separated script runs as written, `CREATE`
  and `INSERT` included ([how it is split](../architecture/scripts.md)).
- **scripts, rows, last:** the page shows the rows of the last statement run; DDL,
  DML or a failure as the last statement means no table.
- **scripts, errors, stop:** a failing statement stops the run: the statements
  after it are not sent.
- **scripts, errors, applied:** the statements before a failing one stay applied.

Fix the failing statement, then put the cursor on the next and use **▶ Run** (or
select from it to the end).

## What's on the page

```
+------------------------------------------------------------+
| Scripts [New script v] [Save] [Rename] [Delete]            |
|                                       [Export] [Import]    |
|                                    [Min] [S] [M] [L] [XL]  |
| +--------------------------------------------------------+ |
| | CREATE TABLE t (id INTEGER);                           | |  <- SQL textarea
| | INSERT INTO t VALUES (1), (2);                         | |
| | SELECT * FROM t|                                       | |
| +--------------------------------------------------------+ |
| [> Run] [>> Run all]                                       |
| 3 statements - 2 rows - 6 ms                               |  <- status line
| +--------------------------------------------------------+ |
| | id                                                     | |  <- the last
| | 1                                                      | |     statement's rows
| | 2                                                      | |
| +--------------------------------------------------------+ |
+------------------------------------------------------------+
```

- **scripts, editor, sizes:** **Min / S / M / L / XL** set the textbox's height;
  **Min** collapses it, keeping the text, so the table gets the room.
- **scripts, run, current:** **▶ Run** (**Ctrl/⌘+Enter**) runs the statement under
  the cursor.
- **scripts, run, selection:** **▶ Run** runs the selection when there is one.
- **scripts, run, all:** **▶▶ Run all** (**Ctrl/⌘+Shift+Enter**) runs the whole
  script.

The results table is the same grid as the dashboard widget and the explorer.

## Save a script

The header keeps scripts by name, per workspace; every connection lists them.

- **scripts, save, pick:** picking a script, or **New script**, replaces the text
  and clears the status line and table; it never runs the script.
- **scripts, save, confirm:** a pick asks first when the text shown is unsaved and
  not empty.
- **scripts, save, gone:** picking a script deleted elsewhere keeps the text and
  says the script no longer exists.
- **scripts, save, load failure:** a script that fails to load leaves the text and
  the list as they are.
- **scripts, save, button:** **Save** stores the text, and reads **Saved** while
  the text equals the stored one.
- **scripts, save, name:** on the scratchpad (**New script**) **Save** asks for a
  name and refuses one already taken.
- **scripts, save, limits:** a script is up to 100,000 characters and not blank;
  its name is letters, digits and `_`, up to 100 characters.
- **scripts, save, rename:** **Rename** renames the script shown.
- **scripts, save, delete:** **Delete** deletes the script; its text stays on the
  scratchpad.
- **scripts, save, waiting:** while a script loads, saves, renames or deletes, the
  list and these buttons wait for it.
- **scripts, save, workspace:** switching workspace keeps the text and shows **New
  script**.

**Export** / **Import** move a script as YAML ([export_import.md](./export_import.md)).

## Statements

Statements are separated by `;`.

- **scripts, statements, quoted:** a `;` inside a string, a quoted name or a
  comment does not end a statement.
- **scripts, statements, blank:** blank statements are dropped.
- **scripts, statements, unterminated:** an unterminated quote keeps the rest of
  the script in one statement, so the database reports the real syntax error.

[scripts.md](../architecture/scripts.md) lists the quotes and comments of each
dialect.

A run opens one connection (one server session on ClickHouse); a
[read-only connection](./connect.md#read-only-connections) runs differently.

- **scripts, run, one connection:** a run's statements share its connection, so
  `BEGIN; …; COMMIT;`, `SET` and temporary tables carry across them.
- **scripts, run, next run:** a temporary table does not carry over from one run to
  the next.
- **scripts, run, transaction:** a script wrapped in `BEGIN; …; COMMIT;` that fails
  applies nothing, on a database with transactions.
- **scripts, run, time limit:** a statement may run for up to 10 minutes, whatever
  the session's [query timeout](./queryview.md#query-timeout).

## The status line

| Last statement run | Line |
| --- | --- |
| Returned rows | `N rows · T ms`; cut at **100 rows**: `first 100 rows, more exist · T ms` |
| No rows (DDL, DML) | the driver's own status: ClickHouse, DuckDB and SQLite `OK`, Postgres its command tag (`INSERT 0 3`), MySQL `OK, N rows affected` |
| Failed | `Statement #k Failed - <the driver's error>` in red |

- **scripts, rows, count:** a run leaves one line: how many statements ran, the
  last one's row count, and the total time.
- **scripts, rows, status:** a last statement without rows shows the driver's own
  status in the line.
- **scripts, errors, named:** the line says which statement failed and why, without
  repeating the statement.
- **scripts, errors, marked:** the failed statement is marked red in the textbox
  until you click into it.
- **scripts, rows, cap:** a statement shows its first 100 rows, and the line says
  more exist.
- **scripts, rows, subquery:** the cap bounds a statement's result, not what a
  subquery feeds it.

The cap exists because the page has no pagination: a bare `SELECT *` must not
pull a whole table into the browser. Page with your own `LIMIT`/`OFFSET`, or
paste the statement into a dashboard's **New query**. Values arrive in the same
JSON shape as every other result ([Results & CSV](./query.md#results--csv)).

## Per driver

- **scripts, clickhouse, format:** a ClickHouse statement with its own `FORMAT`
  clause shows its text in the status line instead of rows.
- **scripts, mysql, comments:** on MySQL `# …` is a line comment, `--` starts one
  only before a space, `/*! … */` is code and `$` belongs to names.
- **scripts, mysql, cap:** a `SELECT` on MySQL stops at the cap on the server too,
  so a `SELECT *` on a big table transfers only what is shown.
- **scripts, files, duckdb:** a DuckDB file is opened read-write for the run, while
  every other page opens it read-only, so a run waits for the queries on that
  file and they wait for the run.
- **scripts, files, memory:** a DuckDB `:memory:` database is new on every run.
- **scripts, files, sqlite:** on SQLite each statement persists as it runs, and a
  script's own `BEGIN`/`COMMIT` works.
- **scripts, neo4j, comments:** on Neo4j the script is Cypher: `// …` is the line
  comment, `--` and `$` are code.
- **scripts, neo4j, status:** a Cypher statement that returns no columns reports
  what it changed (`2 nodes created, 1 relationship created`), or `OK`.
- **scripts, neo4j, graph:** a last statement whose rows hold nodes or
  relationships shows them as a graph beside its table ([graph.md](./graph.md)).
- **scripts, graphql, document:** on GraphQL each statement is a whole document: an
  operation with the fragments it uses.
- **scripts, graphql, mutation:** a `mutation` runs here, and only here.

On MySQL a statement runs in autocommit. Past the 10 minutes, only a `SELECT` is
ended on the server too ([Query timeout](./queryview.md#query-timeout)).

## Session

- **scripts, session, text:** a reload brings back the text, unsaved edits
  included, and the name of the saved script shown.
- **scripts, session, results:** a reload shows no status line or table and never
  re-runs a script.
- **scripts, session, database:** switching database clears the status line and the
  table and keeps the text.

[session.md](./session.md) covers what else a session keeps.

## Agent pushes

- **scripts, agent, run:** MCP `run_script` runs a script as **Run all** does and
  returns the results to the agent.
- **scripts, agent, push:** `push_script` replaces the text and, with `run`, runs
  it in the page.
- **scripts, agent, typing:** a push is refused with `blocked, user editing` while
  you type in the page.
- **scripts, agent, scratchpad:** a push lands on the scratchpad and never changes
  a saved script; on a page you are not typing in it replaces unsaved text.

A push usually goes to a [tab](./mcp.md#let-the-agent-open-its-own-tabs) of the
agent's own. Focus in the page holds the
[edit lock](./query.md#co-edit--edit-lock). See [mcp.md](./mcp.md).

## File writes

- **scripts, files, attach:** on a SQLite connection a script, the agent's
  included, can write any file QueryView's process can: `ATTACH` opens or creates
  any SQLite file, QueryView's own `db.sqlite` among them.
- **scripts, files, folder:** so can a script on a DuckDB folder: `COPY ... TO`
  writes any path.
- **scripts, files, no reach:** a script on a DuckDB file or `:memory:` database
  reaches no other file ([creds.md](./creds.md#duckdb)).

`run_query` refuses the writes.

```sql
ATTACH '/home/user/elsewhere.db' AS x;
CREATE TABLE x.customers_copy AS SELECT * FROM customers
```

Keep an agent off file connections you wouldn't hand it the filesystem for.

On MySQL and Postgres the files are the database server's, and the login's
privileges decide, read-only transaction or not:

- **MySQL**, with the FILE privilege: `SELECT … INTO OUTFILE` / `INTO DUMPFILE`
  write a file, `LOAD_FILE()` reads one.
- **Postgres**, for a superuser: `COPY … TO` writes a file, `COPY … TO PROGRAM`
  runs a command.

The agent's `run_query` guards against a slip:

- **query, agent, server files:** `run_query` refuses `INTO OUTFILE`, `INTO
  DUMPFILE`, `COPY` and `DO` outside quotes and comments.

A `DO` block can run `COPY`. The check reads the text, so it can be dodged, and
scripts get none: give an agent's connection a login without file privileges —
no FILE on MySQL; no superuser, `pg_read_server_files`, `pg_write_server_files`
or `pg_execute_server_program` on Postgres.
