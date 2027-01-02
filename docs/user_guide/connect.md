# Connecting

Add the databases you want to query, open one, and pick a database, all from
the Connect page (`/connect`, laid out in [queryview.md](./queryview.md)). A
connection has two halves: a **type** (the driver, e.g. `clickhouse`) and a
**name** (your label, e.g. `clickhouse`, `prod-ch`). Create one from a **New
connection** card and reopen it from its saved card; your session reconnects
whichever one it was last on. How credentials are kept is in
[creds.md](./creds.md).

## Add a connection

You can save a connection to a ClickHouse, Postgres, MySQL, Neo4j, DuckDB or
SQLite database, or to a GraphQL or REST API.

- Each of the eight drivers has a new-connection form: host, port and credentials, a URL
  for GraphQL and REST, or a file path for DuckDB and SQLite. <!-- req: connect, add, form -->
- Connecting saves the connection under the name given; it is listed among the saved
  connections when you come back. <!-- req: connect, add, saved -->
- A new connection under a name already saved asks before it replaces that one.
  <!-- req: connect, add, replace -->
- **← Connections** goes back to the cards without saving.
  <!-- req: connect, add, back -->

A **New connection** card shows its driver's form in place of the cards
(ClickHouse below).

| Field    | Default     | Notes                                          |
| -------- | ----------- | ---------------------------------------------- |
| Name     | `clickhouse`| Label for the connection (unique key in storage). |
| Host     | `localhost` | ClickHouse host.                               |
| Port     | `8123`      | ClickHouse HTTP interface port.                |
| Username | `default`   | ClickHouse user.                               |
| Password | *(empty)*   | ClickHouse password.                           |
| Show all | on          | Checked while **Database** is blank; checking it clears it. |
| Database | *(empty)*   | The only database listed, opened on connect.   |
| Read-only| off         | Scripts cannot write: see [Read-only connections](#read-only-connections). |

- **Test connection** shows a pass or fail message inline and saves nothing.
  <!-- req: connect, add, test -->
- A named **Database** is the only one listed, and connecting opens on it.
  <!-- req: connect, add, named database -->

## A link that fills the form

An [agent](./mcp.md) opens this link for you when you would rather type the
password yourself.

- `/connect?new=<type>` opens that driver's new-connection form, filled from the link's
  other parameters, each named after a field: `name`, `port`, `username`, `database`, or
  `path` for a file. <!-- req: connect, link, fills -->
- **Host** and **Password** are never read from a link and start blank, so a link cannot
  choose the host the password you type is sent to. <!-- req: connect, link, host -->
- Opening the link removes its parameters from the address, so a reload shows the cards.
  <!-- req: connect, link, spent -->

```
/connect?new=postgres&name=sales_reporting&port=5432&username=reporting
```

## Open a database

- Opening a connection to a server lists its databases to pick from, narrowed by typing.
  <!-- req: connect, open, pick -->
- Picking a database opens its tables and shows `🟢 <connection> · <database>` in the
  top-left corner. <!-- req: connect, open, ready -->
- Opening the app again reconnects to the same connection and database.
  <!-- req: connect, open, again -->
- The connection in use is marked on its card, and the card reopens it on the same
  database. <!-- req: connect, open, active -->
- The database can be switched from any page, in the pill's menu.
  <!-- req: connect, open, switch -->
- The picker and the menu list the databases afresh when opened, so one created since
  the connect appears. <!-- req: connect, open, relist -->
- A database name copies from its row, without selecting it, and from the pill.
  <!-- req: connect, open, copy -->
- **← Connections** on the picker returns to the cards, leaving the connection open.
  <!-- req: connect, open, back -->
- `/?connection=<name>` opens that connection, as its card does.
  <!-- req: connect, open, parameter -->
- A saved card that fails to open shows the error under the cards.
  <!-- req: connect, open, failed -->

The picker highlights the last database used. In both lists the filter matches any
part of a name, **Enter** selects the first match left, and no match says so.
Picking a database makes the [Scripts](./scripts.md) page available and lands on
the explorer ([queryview.md](./queryview.md#landing-page)). Every page's URL keeps
the connection and database, so a copied link reopens them
([session.md](./session.md#links-carry-the-connection)).

## Drivers

ClickHouse, Postgres and MySQL take host/port/username/password and present
a database picker — for ClickHouse and MySQL the picker lists
`SHOW DATABASES`, for Postgres it lists real databases (`pg_database`); the
chosen one is where queries run.
Neo4j takes the same fields and speaks Bolt (port 7687 by default), without
TLS; a blank username connects to a server with authentication off. Its picker
lists the server's databases but `system`. Its queries are Cypher
([query.md](./query.md#cypher-on-neo4j)).

QueryView supports the Neo4j versions that still get hotfixes, as listed on
[Neo4j Supported Versions](https://support.neo4j.com/s/article/115013134648-Neo4j-Supported-Versions):
today 5.26 LTS (until June 2028) and the latest calendar release (2026.11).

GraphQL takes the API's **URL**. Its queries are GraphQL
([query.md](./query.md#graphql)).

- Connecting to a GraphQL API goes straight to the explorer: there is no database to
  pick. <!-- req: connect, graphql, no picker -->
- A **Secret** is sent as the value of the **Header** named, e.g. `Authorization` and
  `Bearer …`, or `X-Api-Key` and the key. <!-- req: connect, graphql, header -->
- With a **Token URL** and **Client ID**, QueryView exchanges the client ID and the
  **Secret** for an access token (OAuth client credentials), with **Scope** and
  **Audience** when filled, and sends that instead.
  <!-- req: connect, graphql, oauth -->

A **REST API** connection makes each GET endpoint a table to browse
([explorer.md](./explorer.md#rest-endpoints)). Fill in one of two:

- A **Schema URL**, the API's OpenAPI or Swagger document, is all a public REST API needs:
  it lists the endpoints and names the API's address. <!-- req: connect, rest, schema -->
- Without a schema, give the **Base URL** and the **Endpoints**, one path a line, with
  [paging](./query.md#rest) where the API has it. <!-- req: connect, rest, config -->
- **Endpoints** is hidden while **Schema URL** is filled. <!-- req: connect, rest, form -->
- A REST API's **Secret** goes only to the API's own host. When the schema is on another
  host, connecting asks you to type the API's address as **Base URL**.
  <!-- req: connect, rest, secret -->

```
Base URL    https://api.example.internal/v1
Endpoints   /orders?page=$page&per_page=$limit
            /orders/{id}
```

**Header**, **Secret** and the OAuth fields are those of GraphQL above.

Public APIs to try; the last two sign in, with the demo credentials they publish:

| API | Kind | Enter | Then |
| --- | --- | --- | --- |
| [Spaceflight News](https://api.spaceflightnewsapi.net/v4/docs/) | OpenAPI 3.0 | **Schema URL** `https://api.spaceflightnewsapi.net/v4/schema/?format=json` | `/v4/articles/` with `search` |
| [PokeAPI](https://pokeapi.co) | OpenAPI 3.1, YAML | **Schema URL** `https://raw.githubusercontent.com/PokeAPI/pokeapi/master/openapi.yml` | `/api/v2/pokemon/{id}/` with `id` 25 |
| [Crossref](https://api.crossref.org) | Swagger 2.0 | **Schema URL** `https://api.crossref.org/swagger-docs` | `/journals` with `query` |
| [Open Brewery DB](https://www.openbrewerydb.org) | no schema | **Base URL** `https://api.openbrewerydb.org/v1`, **Endpoints** `/breweries?page=$page&per_page=$limit` | add `by_state` |
| [NASA](https://api.nasa.gov) | key in a header | **Base URL** `https://api.nasa.gov`, **Endpoints** `/neo/rest/v1/neo/browse?size=$limit`, **Header** `X-Api-Key`, **Secret** `DEMO_KEY` | open the endpoint |
| [Duende demo](https://demo.duendesoftware.com) | OAuth | **Base URL** `https://demo.duendesoftware.com/api`, **Endpoints** `/test`, **Token URL** `https://demo.duendesoftware.com/connect/token`, **Client ID** `m2m`, **Secret** `secret`, **Scope** `api` | `/test` lists the token's claims |

DuckDB takes a **path** (or `:memory:`) and SQLite a **path** to an existing file.

- A `.duckdb` or SQLite file has no picker: connecting goes straight to the explorer.
  <!-- req: connect, drivers, file -->
- SQLite refuses `:memory:`, since every request opens a fresh connection, and never
  creates a missing file. <!-- req: connect, drivers, sqlite -->

When QueryView runs in a container and a connect to `localhost` or `127.0.0.1`
fails, the error suggests `host.docker.internal`
([docker.md](./docker.md#connecting-to-databases-on-your-machine)).

Schema-qualify tables in DuckDB SQL as needed. A DuckDB **folder** gets the folder
picker instead: its subfolders are the "databases" and its data files the tables
([explorer.md](./explorer.md#duckdb-folder-mode)). Every page but the script run
opens a SQLite file read-only. Windows network (UNC) paths like
`\\fileserver\share\reports.db` don't open; map the share to a drive letter
instead.

## Editing and deleting

Each saved card has **✎** and **✕**; a session connection has **💾** and **✕**.

- **✎** reopens the driver form on the saved values, with the name fixed.
  <!-- req: connect, edit, form -->
- Saving the form replaces the connection under its name and opens it.
  <!-- req: connect, edit, saved -->
- The form shows no password, and a blank one keeps the saved one, so a host or user can
  change alone. <!-- req: connect, edit, blank password -->
- **✕** deletes the connection after a confirm. <!-- req: connect, delete, confirm -->
- Deleting a connection disconnects every session on it.
  <!-- req: connect, delete, sessions -->

## From the cards to a database

```
cards -- "New connection" card --> connection form
                                     |
                     +-- Test -------+   (inline pass/fail, stays here)
                     |               |
                     +-- Connect ----+--> database picker
                                              |
                              pick a database |
                                              v
                              (o) <connection> - <database>  (explorer)

cards -- saved card --> opens <name>, activates it --> last visited database
                                                     (else the picker --> pick)
```

## Read-only connections

- Every driver's form has a **Read-only** checkbox, off by default and saved with the
  connection. <!-- req: connect, read only, saved -->
- On a read-only connection a [Scripts](./scripts.md) run is refused its writes, and the
  error shows on the statement. <!-- req: connect, read only, refused -->
- Ticking or unticking **Read-only** reaches every tab already on the connection.
  <!-- req: connect, read only, open tabs -->
- An agent's script on a read-only connection is refused its writes too.
  <!-- req: connect, read only, agent -->

Every other page reads only, so the whole connection is then read-only. It
guards against slips (a script run on the wrong connection, an agent's script
that writes by mistake) and is no substitute for a read-only login: anyone
who can edit the connection can untick it.

A script on such a connection runs differently: each statement gets its own
connection and at most 60 seconds, so `SET`, `USE`, `BEGIN … COMMIT` and
temporary tables do not carry from one statement to the next, and a statement
the agent's `run_query` would refuse is refused. The
[spec page](../specs/connect.md#read-only-connections) lists them.

## Session connections

A **session connection** lives only in memory: gone when its session is deleted or
the backend restarts (the session then reads as disconnected).

- **Session only — don't save** on the new-connection form adds one for this session,
  which no other session sees. <!-- req: connect, session only, add -->
- **💾** on its card makes it a saved connection of yours, under the same name.
  <!-- req: connect, session only, save -->

A name is unique across the saved connections and every session's own.

A cooperating agent stays in a lane of its own
([MCP tools](../specs/mcp.md#tools)):

- A connection the agent adds is never saved: every tab lists it until it is removed or
  the backend restarts. <!-- req: connect, agent, add -->
- A connection the agent adds is always [read-only](#read-only-connections); to write,
  the agent uses one of yours that is not. <!-- req: connect, agent, add, read only -->
- A connection the agent added has an `agent` badge on its card; yours have none.
  <!-- req: connect, agent, badge -->
- The agent opens tabs on, and queries, any unlocked connection it can
  [reach](#agent-file-paths), without switching yours. <!-- req: connect, agent, use -->
- The agent removes only connections it added; saving one makes it yours.
  <!-- req: connect, agent, remove -->
- When the agent adds or removes a connection, an armed tab's lists refresh.
  <!-- req: connect, agent, refresh -->

This is not a security boundary. For one, lock the connection, and give a
connection the agent may use a login without file privileges
([scripts.md](./scripts.md#file-writes)).

## Environment connections

An operator can hand QueryView its connections through environment variables instead of
the form. They are read once, when the server starts, and never written to disk.

```
QV_CONNECTION_0_NAME=warehouse
QV_CONNECTION_0_TYPE=clickhouse
QV_CONNECTION_0_HOST=db.example.internal
QV_CONNECTION_0_PORT=8443
QV_CONNECTION_0_USERNAME=reader
QV_CONNECTION_0_PASSWORD=...
```

- The number groups one connection's variables; a second connection uses `1`, and so on.
  `NAME` and `TYPE` are required, and the other fields are the ones the form for that
  type has (`HOST`, `PORT`, `USERNAME`, `PASSWORD`, `DATABASE`, `READ_ONLY`, `PATH`, `URL`, …).
  <!-- req: connect, env, variables -->
- A variable the server cannot use stops it from starting, with a message naming the
  variable. <!-- req: connect, env, invalid -->
- Its card has an `env` badge and no **💾**, **✎**, lock or **✕**: to change or remove it,
  change its variables and restart. <!-- req: connect, env, card -->
- Every tab, the agent and [hooks](./hooks.md) can use it, and it cannot be
  [locked](#locked-connections). Keep a connection the agent must not reach as a locked
  saved one. <!-- req: connect, env, shared -->
- A saved connection that already has the name keeps it. Its card then shows **⚠**,
  naming the variable that was skipped: rename or delete one of the two and restart.
  <!-- req: connect, env, clash -->

`queryview export-env` writes your saved connections out in this form:
[creds.md](./creds.md#exporting-connections).

## Agent file paths

DuckDB and SQLite read local files. The agent uses one only inside the
folders and files you list in `AGENT_FILE_PATHS`.

- The agent adds, opens and queries a DuckDB or SQLite file, or a DuckDB folder, inside
  the listed paths like any other connection, and is refused one outside them; unset, it
  is refused all. <!-- req: connect, files, paths -->
- A DuckDB folder inside the listed paths reaches only its own files, in your queries and
  scripts too, and takes full paths only. <!-- req: connect, files, folder -->
- A SQLite file inside the listed paths refuses `ATTACH` in your scripts too.
  <!-- req: connect, files, attach -->

Arming a session does not widen the list: on a file outside it, or an in-memory DuckDB,
the agent can neither query nor push to your tab.

Separate entries with `:` (`;` on Windows).
[MCP tools](../specs/mcp.md#agent-file-paths) states what counts. A dashboard then
shows a text or Markdown file as it is at each run:

```sql
SELECT content FROM read_text('/home/user/analytics/STATUS.md')
```

```sh
AGENT_FILE_PATHS=/home/user/analytics:/data/sales_reporting.duckdb queryview
```

## Locked connections

- The lock on a saved connection's card asks for a passphrase and locks it.
  <!-- req: connect, lock, card -->
- On a locked connection every MCP tool that reads or writes data answers `connection is
  locked`, and `session_info` gives no name, type, database or tables.
  <!-- req: connect, lock, agent -->
- The agent's connection lists leave a locked connection out, even while a tab has it
  unlocked. <!-- req: connect, lock, hidden -->
- A REST call without the tab's unlock token is refused too (`403`).
  <!-- req: connect, lock, rest -->
- The locking tab keeps working, and a reload keeps it unlocked.
  <!-- req: connect, lock, tab -->
- A tab without the token is asked for the passphrase before it can use the connection;
  a wrong one is refused. <!-- req: connect, lock, asks -->
- Editing a locked connection asks for the passphrase first.
  <!-- req: connect, lock, edit -->
- Deleting a locked connection needs its passphrase. <!-- req: connect, lock, delete -->
- Removing the lock takes the passphrase and lets the agent back in.
  <!-- req: connect, lock, remove -->

The lock is the connection's stored state, an unlock only that tab's. Session
connections are never locked. A lock holds against the API only: an agent's
script on an unlocked SQLite connection or DuckDB folder can reach every file
QueryView can, a locked connection's file and `db.sqlite` included
([scripts.md](./scripts.md#file-writes)). A
[federated dashboard](./dashboard_authoring.md#federated-dashboards) naming a
locked connection runs its queries only from an unlocked tab; the
[federated pill](./queryview.md#whats-on-the-page) marks it 🔒 with **Unlock**.

Cancelling the prompt disconnects. Closing the tab, or a restart, drops its unlock,
so the next use asks again. There is no reset for a forgotten passphrase.

Not covered: typing the passphrase where the agent can read it, or handing the
agent the browser tab that holds the token. Nor a caller that makes its own
REST calls with the session id: `GET /api/session` and the connection list
still give a locked connection's name, type and database list, because a tab
needs them to ask for the passphrase.

## Sessions & reconnecting

Each **session** has one active connection, so two tabs can sit on two
different connections and databases at once. Saved connections themselves are
shared. How the session's row records its connection is in
[specs/session.md](../specs/session.md#how-it-is-stored).

- On a failed reconnect (server down, bad credentials) the app falls back to
  Connect; the saved connection is left in place to retry.
- If the connection was since deleted, or its config no longer decrypts, the
  session reads as disconnected; it is not repaired or repointed.

A session with no connection is disconnected, and stays that way across
restarts.
