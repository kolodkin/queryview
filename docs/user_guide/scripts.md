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

- A `;`-separated script runs as written, `CREATE` and `INSERT` included ([how it is
  split](../specs/scripts.md)). <!-- req: scripts, run, as written -->
- The Scripts page shows the rows of the last statement run; DDL, DML or a failure as
  the last statement means no table. <!-- req: scripts, rows, last -->
- A failing statement stops the run: the statements after it are not sent.
  <!-- req: scripts, errors, stop -->
- The statements before a failing one stay applied.
  <!-- req: scripts, errors, applied -->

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

- **Min / S / M / L / XL** set the textbox's height.
  <!-- req: scripts, editor, sizes -->
- **Min** collapses the textbox, keeping its text, so the table gets the room.
  <!-- req: scripts, editor, min -->
- **▶ Run** (**Ctrl/⌘+Enter**) runs the statement under the cursor.
  <!-- req: scripts, run, current -->
- **▶ Run** runs the selection when there is one. <!-- req: scripts, run, selection -->
- **▶▶ Run all** (**Ctrl/⌘+Shift+Enter**) runs the whole script.
  <!-- req: scripts, run, all -->

The results table is the same grid as the dashboard widget and the explorer.

## Save a script

The header keeps scripts by name, per workspace; every connection lists them.

- Picking a saved script, or **New script**, replaces the text and clears the status
  line and table; it never runs the script. <!-- req: scripts, save, pick -->
- A pick asks first when the text shown is unsaved and not empty.
  <!-- req: scripts, save, confirm -->
- Picking a script deleted elsewhere keeps the text and says the script no longer
  exists. <!-- req: scripts, save, gone -->
- A script that fails to load leaves the text and the list as they are.
  <!-- req: scripts, save, load failure -->
- **Save** stores the text, and reads **Saved** while the text equals the stored one.
  <!-- req: scripts, save, button -->
- On the scratchpad (**New script**) **Save** asks for a name and refuses one already
  taken. <!-- req: scripts, save, name -->
- A script is up to 100,000 characters and not blank.
  <!-- req: scripts, save, limits -->
- A script's name is letters, digits and `_`, up to 100 characters.
  <!-- req: scripts, save, name rule -->
- **Rename** renames the script shown. <!-- req: scripts, save, rename -->
- **Delete** deletes the script; its text stays on the scratchpad.
  <!-- req: scripts, save, delete -->
- While a script loads, saves, renames or deletes, the list and these buttons wait for
  it. <!-- req: scripts, save, waiting -->
- Switching workspace keeps the text and shows **New script**.
  <!-- req: scripts, save, workspace -->

**Export** / **Import** move a script as YAML ([export_import.md](./export_import.md)).

## Statements

Statements are separated by `;`.

- A `;` inside a string, a quoted name or a comment does not end a statement.
  <!-- req: scripts, statements, quoted -->
- Blank statements are dropped. <!-- req: scripts, statements, blank -->
- An unterminated quote keeps the rest of the script in one statement, so the database
  reports the real syntax error. <!-- req: scripts, statements, unterminated -->

[specs/scripts.md](../specs/scripts.md) lists the quotes and comments of each
dialect.

A run opens one connection (one server session on ClickHouse); a
[read-only connection](./connect.md#read-only-connections) runs differently.

- A run's statements share its connection, so `BEGIN; …; COMMIT;`, `SET` and temporary
  tables carry across them. <!-- req: scripts, run, one connection -->
- A temporary table does not carry over from one run to the next.
  <!-- req: scripts, run, next run -->
- A script wrapped in `BEGIN; …; COMMIT;` that fails applies nothing, on a database with
  transactions. <!-- req: scripts, run, transaction -->
- A statement may run for up to 10 minutes, whatever the session's [query
  timeout](./queryview.md#query-timeout). <!-- req: scripts, run, time limit -->

## The status line

| Last statement run | Line |
| --- | --- |
| Returned rows | `N rows · T ms`; cut at **100 rows**: `first 100 rows, more exist · T ms` |
| No rows (DDL, DML) | the driver's own status: ClickHouse, DuckDB and SQLite `OK`, Postgres its command tag (`INSERT 0 3`), MySQL `OK, N rows affected` |
| Failed | `Statement #k Failed - <the driver's error>` in red |

- A run leaves one line: how many statements ran, the last one's row count, and the
  total time. <!-- req: scripts, rows, count -->
- A last statement without rows shows the driver's own status in the line.
  <!-- req: scripts, rows, status -->
- The line says which statement failed and why, without repeating the statement.
  <!-- req: scripts, errors, named -->
- The failed statement is marked red in the textbox until you click into it.
  <!-- req: scripts, errors, marked -->
- A statement shows its first 100 rows, and the line says more exist.
  <!-- req: scripts, rows, cap -->
- The cap bounds a statement's result, not what a subquery feeds it.
  <!-- req: scripts, rows, subquery -->

The cap exists because the page has no pagination: a bare `SELECT *` must not
pull a whole table into the browser. Page with your own `LIMIT`/`OFFSET`, or
paste the statement into a dashboard's **New query**. Values arrive in the same
JSON shape as every other result ([Results & CSV](./query.md#results--csv)).

## Per driver

- A ClickHouse statement with its own `FORMAT` clause shows its text in the status line
  instead of rows. <!-- req: scripts, clickhouse, format -->
- On MySQL `# …` is a line comment, `--` starts one only before a space, `/*! … */` is
  code and `$` belongs to names. <!-- req: scripts, mysql, comments -->
- A `SELECT` on MySQL stops at the cap on the server too, so a `SELECT *` on a big table
  transfers only what is shown. <!-- req: scripts, mysql, cap -->
- A DuckDB file is opened read-write for the run, while every other page opens it
  read-only, so a run waits for the queries on that file and they wait for the run.
  <!-- req: scripts, files, duckdb -->
- A DuckDB `:memory:` database is new on every run. <!-- req: scripts, files, memory -->
- On SQLite each statement persists as it runs, and a script's own `BEGIN`/`COMMIT`
  works. <!-- req: scripts, files, sqlite -->
- On Neo4j the script is Cypher: `// …` is the line comment, `--` and `$` are code.
  <!-- req: scripts, neo4j, comments -->
- A Cypher statement that returns no columns reports what it changed (`2 nodes created,
  1 relationship created`), or `OK`. <!-- req: scripts, neo4j, status -->
- A last statement whose rows hold nodes or relationships shows them as a graph beside
  its table ([graph.md](./graph.md)). <!-- req: scripts, neo4j, graph -->
- On Postgres, a last statement's rows open as a table, with **Graph** and **Side by
  side** to draw them ([Rows as a graph](#rows-as-a-graph)).
  <!-- req: scripts, sql graph, shown -->
- On GraphQL each statement is a whole document: an operation with the fragments it
  uses. <!-- req: scripts, graphql, document -->
- A GraphQL `mutation` runs on the Scripts page, and only there.
  <!-- req: scripts, graphql, mutation -->

On MySQL a statement runs in autocommit. Past the 10 minutes, only a `SELECT` is
ended on the server too ([Query timeout](./queryview.md#query-timeout)).

## Rows as a graph

On Postgres, pick **Graph** or **Side by side** to draw the rows of the last statement
run as the [Explorer](./explorer.md#rows-as-a-graph) draws a table's. A join of books and
authors gives two nodes and a relationship per row:

```sql
SELECT b.id, b.title, b.author_id, a.id, a.name
FROM books b JOIN authors a ON a.id = b.author_id
```

- Each row gives a node for every table whose whole primary key it holds, labelled with
  the table and listing the columns selected from it. <!-- req: scripts, sql graph, node -->
- A row that also holds a foreign key and the key it points to gives a relationship, named
  after the constraint. <!-- req: scripts, sql graph, relationship -->
- **Table** keeps the rows as returned, computed columns included.
  <!-- req: scripts, sql graph, table -->
- The graph is looked up when one of those views is first picked, once per result.
  <!-- req: scripts, sql graph, lookup once -->
- A new run drops a graph still being looked up for the result before.
  <!-- req: scripts, sql graph, late -->
- When nothing can be drawn, such as rows without a whole primary key, the page says why
  in place of the graph. <!-- req: scripts, sql graph, table alone -->
- When the statements before may have made a name mean another table than it does after
  the run, the page says so instead of drawing. <!-- req: scripts, sql graph, unsure -->
- Columns that come through a subquery or a CTE count as their table's.
  <!-- req: scripts, sql graph, nested -->

An aggregate, a `UNION`, a view and an `INSERT … RETURNING` are not drawn either, nor is
a script that uses a temporary table or leaves its transaction open. If the page says
several schemas have a table's name, use **▶ Run** on the last statement alone.
The tables and key types drawn are the Explorer's. A column merged by `JOIN … USING`
counts for one of its tables only: to draw both, select `b.author_id, a.author_id`.

## Session

- A reload brings back the text, unsaved edits included, and the name of the saved
  script shown. <!-- req: scripts, session, text -->
- A reload shows no status line or table and never re-runs a script.
  <!-- req: scripts, session, results -->
- Switching database clears the status line and the table and keeps the text.
  <!-- req: scripts, session, database -->

[session.md](./session.md) covers what else a session keeps.

## Agent pushes

- MCP `run_script` runs a script as **Run all** does and returns the results to the
  agent. <!-- req: scripts, agent, run -->
- `push_script` replaces the text and, with `run`, runs it in the page.
  <!-- req: scripts, agent, push -->
- A push is refused with `blocked, user editing` while you type in the page.
  <!-- req: scripts, agent, typing -->
- A push lands on the scratchpad and never changes a saved script.
  <!-- req: scripts, agent, scratchpad -->
- A push on a page you are not typing in replaces unsaved text.
  <!-- req: scripts, agent, unsaved -->

A push usually goes to a [tab](./mcp.md#let-the-agent-open-its-own-tabs) of the
agent's own. Focus in the page holds the
[edit lock](./query.md#co-edit--edit-lock). See [mcp.md](./mcp.md).

## File writes

- On a SQLite connection a script, the agent's included, can write any file QueryView's
  process can: `ATTACH` opens or creates any SQLite file, QueryView's own `db.sqlite`
  among them. <!-- req: scripts, files, attach -->
- A script on a DuckDB folder can write any path too, with `COPY ... TO`.
  <!-- req: scripts, files, folder -->
- On a DuckDB folder inside [`AGENT_FILE_PATHS`](./connect.md#agent-file-paths) a script
  writes only inside that folder, and cannot lift the limit.
  <!-- req: scripts, files, folder, limited -->
- A script on a DuckDB file or `:memory:` database reaches no other file
  ([creds.md](./creds.md#duckdb)). <!-- req: scripts, files, no reach -->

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

- `run_query` refuses `INTO OUTFILE`, `INTO DUMPFILE`, `COPY` and `DO` outside quotes
  and comments. <!-- req: query, agent, server files -->

A `DO` block can run `COPY`. The check reads the text, so it can be dodged, and
scripts get none: give an agent's connection a login without file privileges —
no FILE on MySQL; no superuser, `pg_read_server_files`, `pg_write_server_files`
or `pg_execute_server_program` on Postgres.
